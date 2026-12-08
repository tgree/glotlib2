import collections
import math

import numpy as np
from OpenGL import GL

from . import matrix
from . import constants
from . import ticker
from . import colors
from . import miter_lines
from . import tick_scalers
from .gl_object import GLObject
from .label import Label
from .hline import HLine
from .vline import VLine
from .vstrip import VStrip
from .series import Series
from .step_series import StepSeries
from .sorted_x_series import SortedXMixin, SortedXSeries, SortedXStepSeries


PAD_L       = 0.025
PAD_B       = 0.025
MAX_H_TICKS = 10
MAX_V_TICKS = 7

# An axis keeps its grid while its span stays within this fraction of the
# span the grid was made for: a thousandth of a pixel across 10,000.
GRID_TOL = 1e-7


# The plot's pixel grid in plot X: pixel edges are at anchor plus whole
# multiples of dx, the view's left edge is phi pixels right of edge k, and
# the plot is ncols pixels wide.  |phi| <= 0.5.
XGrid = collections.namedtuple('XGrid', ('anchor', 'dx', 'k', 'phi',
                                         'ncols'))


class DragState:
    def __init__(self, plot, mbs):
        self.plot            = plot
        self.mbs             = mbs
        self.click_fb_point  = plot.context_to_data(mbs.click_x, mbs.click_y)
        self.moving          = False

    def handle_mouse_moved(self, x, y):
        self.moving = True
        try:
            self.plot._set_axes_from_point(self.click_fb_point, (x, y))
        finally:
            self.moving = False

    def handle_view_moved(self):
        '''
        The view moved for some other reason than this drag (a snap, a zoom,
        a new view set by the program), so the point grabbed is no longer
        under the mouse.  Grab the one that is, so the drag carries on from
        the new view.
        '''
        ctx = self.plot.ctx
        if self.moving or ctx.mouse_x is None or not self.plot._has_area():
            return
        self.click_fb_point = self.plot.context_to_data(ctx.mouse_x,
                                                        ctx.mouse_y)


class NoAspect:
    @staticmethod
    def apply(wh, _ctx_wh):
        return wh

    @staticmethod
    def adjust_vert(wh, _ctx_wh):
        return wh

    @staticmethod
    def adjust_horiz(wh, _ctx_wh):
        return wh


class SquareAspect:
    @staticmethod
    def apply(wh, ctx_wh):
        '''
        Grow the dimension of the smaller axis until a square aspect ratio is
        achieved.  A plot with no area has no aspect ratio, so wh is returned
        unchanged.
        '''
        if ctx_wh[0] <= 0 or ctx_wh[1] <= 0:
            return wh
        ctx_aspect = ctx_wh[0] / ctx_wh[1]
        wh_aspect  = wh[0] / wh[1]
        if ctx_aspect < wh_aspect:
            return (wh[0], wh[0] / ctx_aspect)
        return (wh[1] * ctx_aspect, wh[1])

    @staticmethod
    def adjust_vert(wh, ctx_wh):
        '''
        Adjust the vertical dimension to achieve a square aspect ratio.
        '''
        if ctx_wh[0] <= 0 or ctx_wh[1] <= 0:
            return wh
        ctx_aspect = ctx_wh[1] / ctx_wh[0]
        return (wh[0], wh[0] * ctx_aspect)

    @staticmethod
    def adjust_horiz(wh, ctx_wh):
        '''
        Adjust the horizontal dimension to achieve a square aspect ratio.
        '''
        if ctx_wh[0] <= 0 or ctx_wh[1] <= 0:
            return wh
        ctx_aspect = ctx_wh[0] / ctx_wh[1]
        return (wh[1] * ctx_aspect, wh[1])


class Axis:
    '''
    The range shown along one axis, by one plot or several that share it.

    It also keeps a grid fixed in data coordinates, that its plots split
    reduced series into columns by: grid_anchor is a pixel edge, and the
    plots' pixels are grid_span wide in all.  The grid stays while the
    view slides at the same span, so that the columns stay the same, and
    starts afresh at the view's left edge when the span changes or a plot
    changes size.
    '''
    def __init__(self):
        self.min         = -1
        self.max         = 1
        self.plots       = set()
        self.grid_anchor = None
        self.grid_span   = None

    def add(self, plot, dim):
        self.plots.add(plot)
        if dim is not None:
            self.min, self.max = dim
            self._new_grid()

    def _new_grid(self):
        self.grid_anchor = self.min
        self.grid_span   = self.max - self.min

    def _check_grid(self):
        '''
        Starts a new grid unless the span is the one the grid was made for,
        give or take float rounding.
        '''
        span = self.max - self.min
        if (self.grid_span is None or
                not abs(span - self.grid_span) <= GRID_TOL * abs(span)):
            self._new_grid()


class Plot(GLObject):
    '''
    Class to display a plot in a GLContext.

    Data series can be added to the plot to display data points as lines, steps
    or points.  Horizontal and vertical lines can be added to annotate the data
    such as drawing origin lines or tracking the mouse position.

    As with any standard OpenGL program, we maintain a model-view-projection
    matrix.  This orthographic matrix allows us to quickly translate the camera
    and scale the data in a vertex shader so that no data buffers need to be
    updated.

    OpenGL uses 32-bit single-precision floating-point units for everything.
    In order to be able to zoom way in (which can quickly hit the precision
    limit of a float) or to pan very far from the origin (floats lose precision
    the further they get from 0) we maintain a renormalization matrix in
    addition to the MVP matrix.  When our MVP matrix gets to a point where we
    are going to start hitting the 32-bit float precision, we perform a
    renormalization step.  Renormalization takes all the original data (which
    is stored in 64-bit double-precision) and transforms a 32-bit copy so that
    the data we are trying to view gets moved to the origin and scaled so that
    the unit cube displays exactly what we were looking at before.  This
    transform is recorded in the renormalization matrix (rmatrix) and then the
    MVP matrix is reset to the unit cube.  Since the renormalization of data
    requires us to download all new vertex data to the GPU, it is an expensive
    step and only done when necessary.  The upside is that with the section of
    data that we are interested in now being situated at the origin, we have
    the full 32-bit float precision to play with again for zooming and panning.
    '''
    ASPECT_MAP = {
        constants.ASPECT_NONE   : NoAspect,
        constants.ASPECT_SQUARE : SquareAspect,
    }

    def __init__(self, gl_parent, bounds=(0, 0, 1, 1), limits=None,
                 _colors=None, max_h_ticks=MAX_H_TICKS, max_v_ticks=MAX_V_TICKS,
                 aspect=constants.ASPECT_NONE, sharex=None, sharey=None,
                 label_font=None, border_width=1,
                 h_scaler=tick_scalers.no_op_scaler,
                 v_scaler=tick_scalers.no_op_scaler,
                 **kwargs):
        super().__init__(gl_parent, **kwargs)

        self.bounds          = bounds
        self.color_iter      = (colors.cycle(_colors)
                                if _colors else colors.cycle(colors.tab10))
        self.max_h_ticks     = max_h_ticks
        self.max_v_ticks     = max_v_ticks
        self.h_tick_factor   = None
        self.v_tick_factor   = None
        self.h_scaler        = h_scaler
        self.v_scaler        = v_scaler
        self.aspect          = Plot.ASPECT_MAP[aspect]
        self.x_axis          = sharex if sharex else Axis()
        self.y_axis          = sharey if sharey else Axis()

        # The screen coordinates of our plot.  The extend from (x, y) to
        # (x + w, y + h).  This is used all over the place for things like
        # placing objects in the right position on the window or translating
        # mouse coordinates into plot coordinates and from there into data
        # coordinates via the matrices.
        self.x = None
        self.y = None
        self.w = None
        self.h = None

        # The framebuffer coordinates of our plot: the same rectangle, scaled
        # by the framebuffer-to-screen ratio and rounded to whole pixels.
        # The GL viewport is set to it to draw the data, which then lands
        # where the conversions above put it.  The border is drawn over the
        # data, along the left and bottom edges inside the rectangle and the
        # right and top edges just outside it.
        self.fb_x = None
        self.fb_y = None
        self.fb_w = None
        self.fb_h = None

        # The plot size that a square plot last scaled its view to.
        self.scaled_wh = None

        # Renormalization matrix and inverse.  These map a rectangle of data
        # coordinates to the range of the unit cube spanning [-1, 1] in all 3
        # dimensions.  When we zoom in too far, we approach the limits of a
        # single-precision float.  If we get too close to the limits then lines
        # displayed on the screen randomly jump around or disappear.  This can
        # also happen if we pan too far from the origin.  To correct this, we
        # do a renormalization step on the actual data points in double-
        # precision math to remap the part of the data space that we want to
        # look at to the unit cube.  This is accomplished by multiplying all
        # the original double-precision data points by the renormalization
        # matrix.  Because it requires altering all of the data buffers stored
        # on the GPU, renormalization is an expensive operation.
        #
        # The default matrices set here will get overridden as soon as our
        # context is displayed and has actual screen dimensions.  These are
        # just simple placeholders so that clients can do things like
        # series.set_x_y_data() before the plot has even been displayed.
        self.rmatrix  = matrix.ortho(-1, 1, -1, 1, -1, 1, dtype=np.float64)
        self.rmatrixi = matrix.unortho(-1, 1, -1, 1, -1, 1, dtype=np.float64)

        # Model-view-projection matrix.  This matrix takes data points in the
        # renormalized space and maps them to screen coordinates.  Whenever a
        # renormalization event is triggered, the MVP matrix is reset to the
        # unit cube, so we render exactly the data bounded by the
        # renormalization matrix.  Then, as we zoom in or out, or pan left or
        # right, we update the MVP matrix without changing the renormalization
        # matrix, just like moving the camera around.  If we zoom in too far,
        # a renormalization event is triggered causing the actual data points
        # to be renormalized using an updated rmatrix, and then the MVP matrix
        # is reset.  The MVP matrix is stored as double-precision values, with
        # the mvp32 matrix being available as single-precision (but currently
        # unused anywhere).
        self.mvp   = None
        self.mvpi  = None
        self.mvp32 = None

        # The MVP matrix that the graph artists are being drawn with: mvp,
        # or mvp snapped to the x axis' grid; see _paint_gl().
        self.draw_mvp = None

        self.mouse_state     = None
        self.series          = []
        self.graph_artists   = []
        self.border_lines    = miter_lines.from_points([(0, 0)] * 6)
        self.border_width    = border_width
        self.h_ticks         = []
        self.v_ticks         = []
        self.snapped         = False
        self.label_font      = label_font or self.ctx.faces.vera(12, 0)

        if limits is not None:
            l, b, r, t = limits
            x_dim = (l, r)
            y_dim = (b, t)
        else:
            x_dim = None
            y_dim = None
        self.x_axis.add(self, x_dim)
        self.y_axis.add(self, y_dim)

        for _ in range(max_h_ticks):
            self.h_ticks.append(Label(self, (0, 0), '', font=self.label_font,
                                      anchor='N'))
        for _ in range(max_v_ticks):
            self.v_ticks.append(Label(self, (0, 0), '', font=self.label_font,
                                      anchor='E'))

        self.x_label = Label(self, (0, 0), '', font=self.label_font, anchor='N',
                             visible=False)
        self.x_label_side = 'bottom'
        self.y_label = Label(self, (0, 0), '', font=self.label_font, anchor='S',
                             visible=False, theta=math.pi / 2)
        self.y_label_side = 'left'

    def _init_gl(self):
        self._gen_bounds()

        l, r = self.x_axis.min, self.x_axis.max
        b, t = self.y_axis.min, self.y_axis.max
        l, r, b, t = self._adjust_lrbt(l, r, b, t)
        self._renormalize(l, r, b, t)
        self._gen_ticks()

    def _adjust_lrbt(self, l, r, b, t, rx=1, ry=1):
        '''
        Given l, r, b, t bounds, adjust them so that the center point of the
        rectangle is maintained but the edges grow/shrink as necessary to
        maintain the plot's data space aspect ratio.
        '''
        w    = (r - l) * rx
        h    = (t - b) * ry
        w, h = self.aspect.apply((w, h), (self.w, self.h))
        xc   = (l + r) / 2
        yc   = (b + t) / 2
        l    = xc - w / 2
        r    = xc + w / 2
        b    = yc - h / 2
        t    = yc + h / 2
        return l, r, b, t

    def _has_area(self):
        '''
        Returns True if the plot covers at least one pixel.  A small enough
        context can leave a plot with zero or even negative width or height;
        such a plot isn't drawn and doesn't scale its view to its size.
        '''
        return self.w > 0 and self.h > 0

    def _handle_resize(self):
        # A square plot scales its view with its size.  If it has had no area
        # since the view was last scaled, scale from the last size it had.
        if self._has_area():
            self.scaled_wh = (self.w, self.h)

        self._gen_bounds()

        if self.aspect != SquareAspect or not self._has_area():
            self._gen_ticks()
        elif self.scaled_wh is not None:
            p_w, p_h = self.scaled_wh
            n_w      = self.w
            n_h      = self.h
            xc, yc   = self.uv_to_data(0, 0)
            self._set_axes_from_point((xc, yc),
                                      (self.x + n_w / 2, self.y + n_h / 2),
                                      rx=(n_w / p_w), ry=(n_h / p_h))
        else:
            # The plot has never had any area, so keep the view's center and
            # grow it to the plot's aspect ratio.
            l, r = self.x_axis.min, self.x_axis.max
            b, t = self.y_axis.min, self.y_axis.max
            self._set_axes_from_limits(*self._adjust_lrbt(l, r, b, t))

    # If resizing breaks or becomes "elastic-y" then uncomment this.  I'd like
    # to avoid the double work though.  On glfw, we seem to get the ctx update
    # after the fb update, and the pyside6 callback has been ordered to invoke
    # the two updates with the ctx update last so it should have similar
    # behaviour.
    # def _resize_gl_fb(self, _w, _h):
    #     self._handle_resize()

    def _resize_gl_ctx(self, _w, _h):
        self._handle_resize()

    def _gen_bounds(self):
        '''
        Safe to call without an active OpenGL context, however it makes use of
        ctx and fb dimensions which are not available until after _init_gl().
        '''
        x = self.x = int((self.bounds[0] + PAD_L) * self.ctx.ctx_w)
        y = self.y = int((self.bounds[1] + PAD_B) * self.ctx.ctx_h)
        w = self.w = (int((self.bounds[2] - self.bounds[0] - PAD_L) *
                      self.ctx.ctx_w))
        h = self.h = (int((self.bounds[3] - self.bounds[1] - PAD_B) *
                      self.ctx.ctx_h))

        x += 0.5
        y += 0.5
        ps = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        vs = miter_lines.vertices_from_poly_points(ps)
        self.border_lines._update(vs)

        r_w = self.ctx.fb_w / self.ctx.ctx_w if self.ctx.ctx_w else 0
        r_h = self.ctx.fb_h / self.ctx.ctx_h if self.ctx.ctx_h else 0
        fb_w       = self.fb_w
        self.fb_x  = round(self.x * r_w)
        self.fb_y  = round(self.y * r_h)
        self.fb_w  = round((self.x + self.w) * r_w) - self.fb_x
        self.fb_h  = round((self.y + self.h) * r_h) - self.fb_y
        if self.fb_w != fb_w:
            self.x_axis._new_grid()

    def _resolution(self):
        '''
        Returns the size of the data viewport in points, which artists size
        their lines by: a line a point wide is then r_w framebuffer pixels
        wide, even when the viewport isn't a whole number of points.
        '''
        return self.fb_w / self.ctx.r_w, self.fb_h / self.ctx.r_h

    def _renormalize(self, l, r, b, t):
        '''
        Renormalizes the data but does not update any GL state.  Callable
        without an active OpenGL context.  This is the only place that the
        renormalization matrix is changed and is expensive because it
        requires all graph artists to renormalize their data sets.
        '''
        # Note: If this update is because we are near the float precision
        # limit, then this is just the equivalent of setting rmatrix to
        # mvp @ rmatrix and then setting mvp to the unit cube.  We also call
        # this when first initializing the matrices, in which case they will
        # both be None and we can't just do that matrix multiply on them.
        # Renormalization may also take place if we randomly jump to a new
        # data location (say by snapping to the data with the space bar) and
        # the float precision at the new location is no longer acceptable.
        self.rmatrix  = matrix.ortho(l, r, b, t, -1, 1, dtype=np.float64)
        self.rmatrixi = matrix.unortho(l, r, b, t, -1, 1, dtype=np.float64)
        self.mvp      = matrix.ortho(-1, 1, -1, 1, -1, 1, dtype=np.float64)
        self.mvpi     = matrix.unortho(-1, 1, -1, 1, -1, 1, dtype=np.float64)
        self.mvp32    = np.array(self.mvp, dtype=np.float32)
        for ga in self.graph_artists:
            ga.renormalize()

    def _gen_ticks(self):
        if self.mouse_state:
            self.mouse_state.handle_view_moved()
        self.ctx.delegate.handle_plot_view_moved(self)

        l, r = self.x_axis.min, self.x_axis.max
        b, t = self.y_axis.min, self.y_axis.max

        prev_h_tick_factor = self.h_tick_factor
        prev_v_tick_factor = self.v_tick_factor
        self.h_tick_factor = self.h_scaler(l, r, self.h_tick_factor)
        self.v_tick_factor = self.v_scaler(b, t, self.v_tick_factor)
        if prev_h_tick_factor != self.h_tick_factor:
            self.ctx.delegate.handle_h_tick_factor_changed(
                    self, prev_h_tick_factor)
        if prev_v_tick_factor != self.v_tick_factor:
            self.ctx.delegate.handle_v_tick_factor_changed(
                    self, prev_v_tick_factor)

        l /= self.h_tick_factor
        r /= self.h_tick_factor
        b /= self.v_tick_factor
        t /= self.v_tick_factor

        ticks, texts = ticker.gen_ticks_and_texts(l, r, Nmax=self.max_h_ticks)
        for i, h_t in enumerate(self.h_ticks):
            if i < len(ticks):
                x = (ticks[i] - l) * self.w / (r - l) if r != l else 0
                h_t.set_pos((self.x + x, self.y))
                h_t.set_text(texts[i])
            else:
                h_t.pos = (0, 0)
                h_t.set_text('')

        ticks, texts = ticker.gen_ticks_and_texts(b, t, Nmax=self.max_v_ticks)
        for i, v_t in enumerate(self.v_ticks):
            if i < len(ticks):
                y = int((ticks[i] - b) * self.h / (t - b)) if t != b else 0
                v_t.set_pos((self.x - 2, self.y + y + 2))
                v_t.set_text(texts[i])
            else:
                v_t.pos = (0, 0)
                v_t.set_text('')

        self._gen_labels()

    def _gen_labels(self):
        if self.x_label_side == 'bottom':
            # The height of the X-axis tick numbers are always the height of
            # the tick (label) font.
            # x_ticks_height = self.label_font.ascender
            x_ticks_height = max(h_t.height for h_t in self.h_ticks)
            self.x_label.set_pos((self.x + self.w / 2,
                                  self.y - x_ticks_height - 6))
        else:
            self.x_label.set_pos((self.x + self.w / 2, self.y + self.h + 18))

        if self.y_label_side == 'left':
            # The width of the Y-axis tick numbers depends on the number of
            # digits and sign being displayed, so we need to calculate it
            # directly.
            y_ticks_width = max(v_t.width for v_t in self.v_ticks)
            self.y_label.set_pos((self.x - y_ticks_width -
                                  (self.label_font.size + 4),
                                  self.y + self.h / 2))
        else:
            self.y_label.set_pos((self.x + self.w + self.label_font.size + 4,
                                  self.y + self.h / 2))

    def _gen_mvp_from_axes(self):
        '''
        Generates mvp and mvpi such that we will be viewing the specified
        rectangle of data dimensions.  This is a simple orthographic
        projection.
        '''
        l, r = self.x_axis.min, self.x_axis.max
        b, t = self.y_axis.min, self.y_axis.max
        ml, mb, _, _ = self.rmatrix @ (l, b, 0, 1)
        mr, mt, _, _ = self.rmatrix @ (r, t, 0, 1)
        self.mvp   = matrix.ortho(ml, mr, mb, mt, -1, 1, dtype=np.float64)
        self.mvpi  = matrix.unortho(ml, mr, mb, mt, -1, 1, dtype=np.float64)
        self.mvp32 = np.array(self.mvp, dtype=np.float32)

        # The precision check works in pixels, so it waits until the plot
        # has some.
        if self._has_area() and self._loses_precision(self.mvp, self.mvpi):
            self._renormalize(l, r, b, t)
        for s in self.series:
            s._check_precision()

        self._gen_ticks()
        self.snapped = False

        self.ctx.mark_dirty()

    def _loses_precision(self, m, mi):
        '''
        Returns True if float32 coordinates drawn with the matrix m, which
        maps them to uv space, are no longer precise enough for the plot's
        current view; mi is the inverse of m.  On each axis, a float32 step
        at the largest coordinate that is in view must stay under a quarter
        of a pixel.  m may rotate or shear, so a step along one coordinate
        axis can move a point both horizontally and vertically.
        '''
        K       = 2**(23 - 2)
        corners = mi @ ((-1, -1,  1,  1),
                        (-1,  1, -1,  1),
                        ( 0,  0,  0,  0),
                        ( 1,  1,  1,  1))
        q_max   = np.abs(corners[:2]).max(axis=1)
        pixels  = np.hypot(m[0, :2] * self.w / 2, m[1, :2] * self.h / 2)
        return bool((q_max * pixels > K).any())

    def _set_axes_from_limits(self, l, r, b, t):
        '''
        Updates the axes so that we will be viewing the specified rectangle of
        data dimensions, then triggers all plots to update as necessary.
        '''
        self.x_axis.min, self.x_axis.max = l, r
        self.y_axis.min, self.y_axis.max = b, t

        # Either axis may be another plot's x axis.
        self.x_axis._check_grid()
        self.y_axis._check_grid()
        plots = (self.x_axis.plots | self.y_axis.plots)
        for p in plots:
            p._gen_mvp_from_axes()

    def _set_axes_from_dimensions_and_point(self, w, h, d_point, p_point):
        '''
        Updates the axes such that we will be viewing a rectangle of data
        dimensions w x h with the (x, y) data point d_point locked to the
        center of the (x, y) plot pixel p_point.
        '''
        p_x_ratio  = (p_point[0] - self.x) / self.w
        p_y_ratio  = (p_point[1] - self.y) / self.h
        l          = d_point[0] - p_x_ratio * w
        r          = l + w
        b          = d_point[1] - p_y_ratio * h
        t          = b + h
        self._set_axes_from_limits(l, r, b, t)

    def _set_axes_from_point(self, d_point, p_point, rx=1, ry=1):
        '''
        Updates the axes such that the current dimensions are unchanged (or
        optionally multiplied by rx and ry) but data point d_point will appear
        under the plot pixel p_point.
        '''
        w = rx * 2 * self.mvpi[0][0] * self.rmatrixi[0][0]
        h = ry * 2 * self.mvpi[1][1] * self.rmatrixi[1][1]
        self._set_axes_from_dimensions_and_point(w, h, d_point, p_point)

    def uv_to_data(self, u, v):
        '''
        Converts a uv coordinate to a data coordinate.  uv space runs from -1
        to 1 in each direction across whatever the plot is displaying at the
        moment of the call, so (0, 0) is the data point at the plot's center.
        It follows every pan and zoom, so it matches the renormalized data
        space only until the view moves after a renormalization.
        '''
        return (self.rmatrixi @ self.mvpi @ (u, v, 0, 1))[:2]

    def context_to_data(self, x, y):
        '''
        Converts a GLContext coordinate to a data coordinate.  Mouse positions
        as returned in the mouse callbacks are in GLContext coordinates.
        '''
        u = 2 * (x - self.x) / self.w - 1
        v = 2 * (y - self.y) / self.h - 1
        return self.uv_to_data(u, v)

    def data_to_uv(self, x, y):
        '''
        Converts a data coordinate to a uv coordinate; the inverse of
        uv_to_data().
        '''
        return (self.mvp @ self.rmatrix @ (x, y, 0, 1))[:2]

    def data_to_context(self, x, y):
        '''
        Converts a data coordinate to a GLContext coordinate.  Mouse positions
        as returned in the mouse callbacks are in GLContext coordinates.
        '''
        u, v = self.data_to_uv(x, y)
        y = (v + 1) * self.h / 2 + self.y
        x = (u + 1) * self.w / 2 + self.x
        return x, y

    def datas_to_contexts(self, X, Y):
        '''
        Converts arrays of data coordinates to arrays of GLContext coordinates.
        '''
        zeros       = np.zeros_like(X)
        ones        = np.ones_like(X)
        points      = np.vstack([X, Y, zeros, ones])
        transformed = self.mvp @ self.rmatrix @ points
        tx, ty      = transformed[0], transformed[1]
        out_y = (ty + 1) * self.h / 2 + self.y
        out_x = (tx + 1) * self.w / 2 + self.x
        return out_x, out_y

    def handle_mouse_down(self, mbs):
        if self.mouse_state:
            return
        if mbs.mods:
            return
        if mbs.button != constants.MOUSE_BUTTON_LEFT:
            return

        self.mouse_state = DragState(self, mbs)

    def handle_mouse_moved(self, x, y):
        if self.mouse_state and self._has_area():
            self.mouse_state.handle_mouse_moved(x, y)

    def handle_mouse_up(self, mbs):
        if not self.mouse_state:
            return
        if mbs.button != self.mouse_state.mbs.button:
            return

        self.mouse_state = None

    def handle_mouse_scrolled(self, x, y, dx, dy, mods):
        dx = max(dx, -99)
        dx = min(dx, 99)
        dy = max(dy, -99)
        dy = min(dy, 99)
        if self.aspect == SquareAspect:
            rx = ry = 1 - dy / 100
        elif (mods & constants.MOD_ANY_SHIFT):
            rx = 1 + dx / 100
            ry = 1 - dy / 100
        elif (mods & constants.MOD_ANY_ALT):
            rx = 1
            ry = 1 - dy / 100
        else:
            rx = ry = 1 - dy / 100

        fx, fy = self.context_to_data(x, y)
        self._set_axes_from_point((fx, fy), (x, y), rx=rx, ry=ry)

    def _add_series(self, cls, points=None, X=None, Y=None, color=None,
                    **kwargs):
        color = colors.make(color, self.color_iter)

        if points is not None:
            vs = np.array(points, dtype=np.float64)
        elif X is not None and Y is not None:
            vs = np.column_stack((X, Y)).astype(np.float64, copy=False)
        else:
            vs = np.column_stack(([], [])).astype(np.float64, copy=False)

        s = cls(self, vs, color=color, **kwargs)
        self.series.append(s)
        self.graph_artists.append(s)
        return s

    def add_lines(self, points=None, sorted_x=False, **kwargs):
        '''
        Adds a set of Lines joining all the specified points.  The points can
        be encoded in a list of (x, y) tuples using the points keyword argument,
        or they can be encoded as separate lists of X and Y coordinates using
        the X and Y keyword arguments.

        Pass sorted_x=True if X never decreases and is never NaN, None or
        infinite, as in a time series, to get a series that keeps it that way
        and draws long data quickly; see SortedXMixin.
        '''
        cls = SortedXSeries if sorted_x else Series
        return self._add_series(cls, points=points, **kwargs)

    def add_points(self, points=None, width=1, sorted_x=False, **kwargs):
        '''
        Adds a set of Points at the specified points.  The points can be
        encoded in a list of (x, y) tuples using the points keyword argument,
        or they can be encoded as separate lists of X and Y coordinates using
        the X and Y keyword arguments.  See add_lines() for sorted_x.
        '''
        cls = SortedXSeries if sorted_x else Series
        return self._add_series(cls, points=points, width=None,
                                point_width=width, **kwargs)

    def add_steps(self, points=None, sorted_x=False, **kwargs):
        '''
        Adds a set of steps between the specified points.  See add_lines()
        for sorted_x.
        '''
        cls = SortedXStepSeries if sorted_x else StepSeries
        return self._add_series(cls, points=points, **kwargs)

    def remove_series(self, s):
        '''
        Removes a series that was added with add_lines(), add_points() or
        add_steps(); raises ValueError if it isn't in this plot.  Its GL
        objects are freed the next time the context is drawn.  The series
        must not be used afterwards, though setting its data does no harm.
        '''
        self.series.remove(s)
        self.graph_artists.remove(s)
        self.ctx._defer(s._free_gl)

    def add_hline(self, y, color=None, **kwargs):
        '''
        Adds a horizontal line at the specified y coordinate.
        '''
        color = colors.make(color, self.color_iter)
        hl    = HLine(self, y, color=color, **kwargs)
        self.graph_artists.append(hl)
        return hl

    def add_vline(self, x, color=None, **kwargs):
        '''
        Adds a vertical line at the specified x coordinate.
        '''
        color = colors.make(color, self.color_iter)
        vl    = VLine(self, x, color=color, **kwargs)
        self.graph_artists.append(vl)
        return vl

    def add_vstrip(self, x1, x2, color=None, **kwargs):
        '''
        Adds a vertical strip between the specified x coordinates.
        '''
        color = colors.make(color, self.color_iter)
        vs    = VStrip(self, x1, x2, color=color, **kwargs)
        self.graph_artists.append(vs)
        return vs

    def _data_bounds(self):
        '''
        Returns the (l, r, b, t) rectangle that holds every visible series as
        drawn, with its transform applied, or None if there is nothing to
        snap to.
        '''
        l = b = math.inf
        r = t = -math.inf
        for s in self.series:
            if not s.visible:
                continue

            bounds = s._bounds()
            if bounds is None:
                continue

            sl, sr, sb, st = bounds
            l = min(l, sl)
            b = min(b, sb)
            r = max(r, sr)
            t = max(t, st)
        if l == r:
            l -= 0.5
            r += 0.5
        if b == t:
            b -= 0.5
            t += 0.5
        if l < r and b < t:
            return (float(l), float(r), float(b), float(t))
        return None

    def _snap_bounds(self):
        # Moving the view calls handle_plot_view_moved(), which may change
        # series transforms (taring to the leftmost visible point, say), and
        # then the bounds just snapped to are stale.  Snap again until they
        # stop changing; a few passes is enough for transforms that settle.
        prev = None
        for _ in range(4):
            lrbt = self._data_bounds()
            if lrbt is None or lrbt == prev:
                break
            l, r, b, t = self._adjust_lrbt(*lrbt, 1.05, 1.05)
            self._set_axes_from_limits(l, r, b, t)
            prev = lrbt

        self.snapped = True

    def snap_bounds(self):
        self.ctx._defer(self._snap_bounds)

    def _set_x_lim(self, l, r):
        b, t = self.y_axis.min, self.y_axis.max
        _, h = self.aspect.adjust_vert((r - l, t - b), (self.w, self.h))
        b    = (b + t - h) / 2
        t    = (b + t + h) / 2
        self._set_axes_from_limits(l, r, b, t)

    def set_x_lim(self, l, r):
        self.ctx._defer(self._set_x_lim, l, r)

    def _set_y_lim(self, b, t):
        l, r = self.x_axis.min, self.x_axis.max
        w, _ = self.aspect.adjust_horiz((r - l, t - b), (self.w, self.h))
        l    = (l + r - w) / 2
        r    = (l + r + w) / 2
        self._set_axes_from_limits(l, r, b, t)

    def set_y_lim(self, b, t):
        self.ctx._defer(self._set_y_lim, b, t)

    def _set_x_label(self, t, side='bottom'):
        self.x_label.set_text(t)
        if t != '':
            self.x_label.show()
        else:
            self.x_label.hide()
        self.x_label_side = side
        self._gen_labels()

    def set_x_label(self, t, side='bottom'):
        self.ctx._defer(self._set_x_label, t, side=side)

    def _set_y_label(self, t, side='left'):
        self.y_label.set_text(t)
        if t != '':
            self.y_label.show()
        else:
            self.y_label.hide()
        self.y_label_side = side
        self._gen_labels()

    def set_y_label(self, t, side='left'):
        self.ctx._defer(self._set_y_label, t, side=side)

    def set_bounds(self, bounds, **kwargs):
        self.ctx._defer(self.ctx.set_plot_bounds, self, bounds, **kwargs)

    def _tree_paint_gl(self):
        # A plot with no area draws nothing, not even its tick labels, which
        # would all pile up in one place.
        if self._has_area():
            super()._tree_paint_gl()
        else:
            self._tree_init_new_gl_children()

    def _x_grid(self):
        '''
        Returns the plot's pixel grid in plot X, an XGrid, from its x axis'
        grid.
        '''
        ax = self.x_axis
        ax._check_grid()
        dx = ax.grid_span / self.fb_w if self.fb_w else 0
        u  = (ax.min - ax.grid_anchor) / dx if dx else 0
        k  = math.floor(u + 0.5)
        return XGrid(ax.grid_anchor, dx, k, u - k, self.fb_w)

    def _snapped_mvp(self):
        '''
        Returns mvp changed to show the view snapped to the plot's grid:
        from its pixel edge nearest the view's left edge, for as many
        pixels of the grid as the plot is wide.
        '''
        g     = self._x_grid()
        sx    = (self.x_axis.max - self.x_axis.min) / (g.dx * g.ncols)
        C     = np.identity(4)
        C[0, 0] = sx
        C[0, 3] = sx - 1 + 2 * g.phi / g.ncols
        return C @ self.mvp

    def _paint_gl(self):
        # Sorted-X series work out what to draw first.  If any of them draws
        # through the reduction, which is laid out on the x axis' grid, the
        # whole plot is drawn snapped to the grid, which moves it by less
        # than half a pixel, so that it stays together.
        reduced = False
        for s in self.series:
            if s.visible and isinstance(s, SortedXMixin):
                reduced |= s._update_view()
        self.draw_mvp = self._snapped_mvp() if reduced else self.mvp
        mvp32 = np.array(self.draw_mvp, dtype=np.float32)

        GL.glViewport(self.fb_x, self.fb_y, self.fb_w, self.fb_h)
        resolution = self._resolution()
        for ga in self.graph_artists:
            ga.draw(0, mvp32, resolution)

        # The border goes over the data, which reaches under it.
        GL.glViewport(0, 0, self.ctx.fb_w, self.ctx.fb_h)
        self.border_lines.bind(0)
        self.border_lines.use_program(self.ctx, self.border_width, 0,
                                      self.ctx.mvp, (0, 0, 0, 1),
                                      (self.ctx.ctx_w, self.ctx.ctx_h))
        self.border_lines.draw()
