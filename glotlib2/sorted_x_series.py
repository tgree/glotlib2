import bisect
import math

import numpy as np

from .series import Series
from .step_series import StepSeries


def _check_x(X):
    '''
    Raises ValueError unless the X array is non-decreasing and finite.  A NaN
    fails the comparison with its neighbours, and in a sorted array only the
    ends can be infinite.
    '''
    if len(X) == 0:
        return
    if not (np.isfinite(X[0]) and np.isfinite(X[-1]) and
            np.all(X[1:] >= X[:-1])):
        raise ValueError('X must be finite and non-decreasing')


class SortedXMixin:
    '''
    Mixin for a series whose X values never decrease and are never NaN, None
    or infinite.  The data setters check this, raising ValueError and leaving
    the data unchanged if new data would break it.

    Knowing that X is sorted lets the series draw only the part of its data
    that is in view.

    index_range() finds the points in a range of X in O(log N) time.
    '''
    STRIDE = 1

    def __init__(self, plot, vertices, **kwargs):
        _check_x(vertices[:, 0])
        self.lines_to_draw  = None
        self.points_to_draw = None
        super().__init__(plot, vertices, **kwargs)

    def _point_x(self):
        '''
        Returns the X values of the data points, as a view.
        '''
        return self.vertices[::self.STRIDE, 0]

    def set_x_data(self, X):
        X = np.asarray(X, dtype=np.float64)
        if len(X) != self.npoints():
            raise ValueError('X must have one value per point')
        _check_x(X)
        super().set_x_data(X)

    def sub_x_y_data(self, index, X, Y):
        X = np.asarray(X, dtype=np.float64)
        if len(X):
            _check_x(X)
            PX  = self._point_x()
            end = index + len(X)
            if index > 0 and not X[0] >= PX[index - 1]:
                raise ValueError('X must not decrease from the point before')
            if end < len(PX) and not X[-1] <= PX[end]:
                raise ValueError('X must not decrease to the point after')
        super().sub_x_y_data(index, X, Y)

    def set_x_y_data(self, X, Y):
        X = np.asarray(X, dtype=np.float64)
        _check_x(X)
        super().set_x_y_data(X, Y)

    def index_range(self, x0, x1):
        '''
        Returns (i0, i1) such that the data points from index i0 up to but
        not including i1 are those with x0 <= X <= x1, in data coordinates,
        before the series' transform.
        '''
        PX = self._point_x()
        return bisect.bisect_left(PX, x0), bisect.bisect_right(PX, x1)

    def _keeps_axes_apart(self):
        A = self.transform
        return A is None or (A[0][1] == 0 and A[1][0] == 0)

    def _view_x_range(self, margin=0):
        '''
        Returns the range of data X, before the series' transform, that the
        plot's view can show, widened by margin pixels on each side.  If the
        transform mixes X and Y, this is the X range of the parallelogram
        that maps to the view.
        '''
        l, r = self.plot.x_axis.min, self.plot.x_axis.max
        b, t = self.plot.y_axis.min, self.plot.y_axis.max
        mx   = margin * (r - l) / self.plot.fb_w
        my   = margin * (t - b) / self.plot.fb_h
        l   -= mx
        r   += mx
        A    = self.transform
        if A is None:
            return l, r
        if self._keeps_axes_apart():
            return tuple(sorted(((l - A[0][3]) / A[0][0],
                                 (r - A[0][3]) / A[0][0])))

        b      -= my
        t      += my
        corners = np.linalg.inv(A) @ ((l, r, l, r), (b, b, t, t),
                                      (0, 0, 0, 0), (1, 1, 1, 1))
        return corners[0].min(), corners[0].max()

    def _update_view(self):
        '''
        Works out which vertices to draw for the plot's current view.
        '''
        # Lines and points just outside the view still cover pixels at its
        # edges, so take in the vertices up to a margin as wide as half the
        # line or point, and a pixel more.
        ncols  = self.plot.fb_w
        wpx    = (self.width or 0) * ncols / self.plot.w
        ppx    = (self.point_width or 0) * self.plot.ctx.r_w
        margin = math.ceil(max(wpx, ppx) / 2) + 1

        N  = len(self.vertices)
        X  = self.vertices[:, 0]
        lo, hi = self._view_x_range(margin)
        a  = bisect.bisect_left(X, lo)
        b  = bisect.bisect_right(X, hi)

        # Draw one more vertex on either side, so that lines reach the edges.
        first = max(a - 1, 0)
        n     = min(b + 1, N) - first
        self.points_to_draw = (first, n)
        self.lines_to_draw  = (self.line_vao, self.vert_vbo, first, n)

    def _line_vertices(self):
        return self.lines_to_draw

    def _point_vertices(self):
        return self.points_to_draw

    def draw(self, z, mvp32, resolution):
        if self.visible:
            self._update_view()
        super().draw(z, mvp32, resolution)


class SortedXSeries(SortedXMixin, Series):
    '''
    A Series whose X values never decrease; see SortedXMixin.
    '''


class SortedXStepSeries(SortedXMixin, StepSeries):
    '''
    A StepSeries whose X values never decrease; see SortedXMixin.  Its
    vertices never decrease in X either: each step vertex repeats the X of
    the point before it.
    '''
    STRIDE = 2
