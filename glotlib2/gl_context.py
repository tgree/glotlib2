import time

from OpenGL import GL

from .gl_object import GLObject
from .event_queue import EventQueue
from .programs import Programs
from .faces import Faces
from .label import FlexLabel
from .plot import Plot
from . import matrix
from . import constants
from . import periodic


# This is the padding on each side of the flexible window area.  Note that
# this amount of padding exists on the left and right sides and on the top and
# bottom sides, so the total padding is double these values.
PAD_H = 0.05
PAD_V = 0.05


def _bounds_hwp(h, w, p):
    '''
    Given a grid of height h and width w, returns the bounds (l, b, r, t) of
    the grid cell p, with coordinates as percentages of the total grid.  The
    value p is specified by numbering the grid cells as follows:

        1, 2, 3, 4,
        5, 6, 7, 8,
        ...

    Note that the first cell is numbered 1.
    '''
    p -= 1
    y  = h - (p // w) - 1
    x  = p % w

    return (x / w, y / h, (x + 1) / w, (y + 1) / h)


def _bounds_hwr(h, w, r):
    '''
    Given a grid of height h and width w, and a tuple r (p0, p1), returns the
    bounds (l, b, r, t) of the smallest rectangle fully enclosing both p0 and
    p1, with coordinates as percentages of the total grid.  The values p0 and
    p1 arespecified by numbering the grid cells as follows:

        1, 2, 3, 4,
        5, 6, 7, 8,
        ...

    Note that the first cell is numbered 1.  In the example above, the range
    (2, 7) and (7, 2) would specify the same rectangle, covering all of cells
    2, 3, 6 and 7.
    '''
    b0 = _bounds_hwp(h, w, r[0])
    b1 = _bounds_hwp(h, w, r[1])
    return (min(b0[0], b1[0]), min(b0[1], b1[1]),
            max(b0[2], b1[2]), max(b0[3], b1[3]))


def _bounds_int(b):
    '''
    Given the value b, in the range 111 to 999, interpret the value as thought
    the first digit were the height of the grid, the second digit were the
    width of the grid and the third digit was the position p in the grid, and
    then use _boudns_hwp() to compute the coordinates.
    '''
    assert 111 <= b <= 999
    h = b // 100
    w = (b % 100) // 10
    p = (b % 10)
    return _bounds_hwp(h, w, p)


def _bounds(b, pad_l=PAD_H, pad_r=PAD_H, pad_b=PAD_V, pad_t=PAD_V):
    if isinstance(b, int):
        c = _bounds_int(b)
    elif isinstance(b, tuple) and len(b) == 3 and isinstance(b[2], int):
        c = _bounds_hwp(*b)
    elif isinstance(b, tuple) and len(b) == 3 and isinstance(b[2], tuple):
        c = _bounds_hwr(*b)
    elif isinstance(b, tuple) and len(b) == 4:
        c = b
    else:
        return None

    return (pad_l + (1 - (pad_l + pad_r))*c[0],
            pad_b + (1 - (pad_b + pad_t))*c[1],
            pad_l + (1 - (pad_l + pad_r))*c[2],
            pad_b + (1 - (pad_b + pad_t))*c[3])


class MouseButtonState:
    def __init__(self, plot, button, x, y, mods):
        self.plot    = plot
        self.button  = button
        self.click_x = x
        self.click_y = y
        self.mods    = mods


class GLContextDelegate:
    '''
    Receives notifications from a GLContext.  Subclass it and override the
    methods you need; the defaults do nothing.  All of them are called on
    the GUI thread.  Some are called while the context is being drawn, so
    they should not raise.

    Mouse positions are GLContext coordinates: window points (not
    framebuffer pixels) with the origin at the bottom left.
    Plot.context_to_data() converts them to a plot's data coordinates.
    '''
    def handle_mouse_moved(self, plot, x, y):
        '''
        The mouse moved to (x, y).  plot is the Plot under the mouse, or
        None.  Plots have already handled the move, e.g. to pan while the
        left button is held.
        '''

    def handle_mouse_down(self, mbs):
        '''
        A mouse button was pressed.  mbs is a MouseButtonState holding the
        Plot under the mouse (or None), the button (MOUSE_BUTTON_LEFT, etc.),
        the click position in click_x and click_y and the modifier mask in
        mods.  The plot has already handled it: an unmodified left click
        there starts a pan.
        '''

    def handle_mouse_up(self, mbs, x, y):
        '''
        A mouse button was released at (x, y).  mbs is the MouseButtonState
        from the matching press, or None if the press wasn't seen (e.g. it
        happened outside the window).
        '''

    def handle_key_press(self, key):
        '''
        A key was pressed.  Printable keys arrive as one-character strings
        ('a', '1'), others as glotlib2.constants KEY_* values; modifier keys
        are reported too.  The space bar is not: it snaps the plot under the
        mouse to its data.  Key releases are not reported.
        '''

    def handle_plot_view_moved(self, plot):
        '''
        The plot is regenerating its ticks because its view may have
        changed: after panning, zooming or setting its limits, when the
        window is resized and when it is first drawn.  Called before the
        tick factors are updated, possibly while the plot is being drawn.
        '''

    def handle_h_tick_factor_changed(self, plot, old_h_tick_factor):
        '''
        The plot's horizontal tick scaler chose a new factor; tick values
        are now divided by plot.h_tick_factor.  old_h_tick_factor is the
        previous factor, or None the first time, so this is also the place
        to set the initial axis label.  Possibly called while the plot is
        being drawn.  See glotlib2.tick_scalers.
        '''

    def handle_v_tick_factor_changed(self, plot, old_v_tick_factor):
        '''
        As handle_h_tick_factor_changed(), for the vertical axis and
        plot.v_tick_factor.
        '''

    def update_geometry(self):
        '''
        Called on every tick of the rate set by GLContext.set_fps(), on the
        GUI thread and outside drawing.  Use it to animate:
        GLContext.frame_time holds the seconds since the first tick.  Return
        True to have the context redrawn.  Changes made through glotlib2
        (limits, data, transforms, label text and so on) redraw it anyway, so
        that is only needed for changes it can't see.  When nothing changes,
        nothing is redrawn, so ticks can keep running while nothing animates.
        '''
        return False


class GLContext(GLObject):
    def __init__(self, msaa=None, delegate=None):
        super().__init__(None)

        self._event_queue = EventQueue()

        self.opengl_context = None
        self.msaa = msaa
        self.programs = Programs()
        self.faces = Faces()

        self.ctx_w = None
        self.ctx_h = None
        self.fb_w  = None
        self.fb_h  = None
        self.mvp   = None
        self.r_w   = None
        self.r_h   = None

        self.mouse_x = None
        self.mouse_y = None
        self.mouse_button_state = {}

        self._stencil_id = 0

        self._modifier_mask = 0

        self.plots = []
        self.frame_time_0 = None
        self.frame_time = 0
        self.fps_ticker = None
        self._tick_pending = False
        self._paint_pending = False

        self.delegate = delegate or GLContextDelegate()

    def is_active(self):
        '''
        Returns true if we are bound to the current thread's OpenGL context.
        '''
        raise NotImplementedError

    def set_fps(self, fps):
        '''
        Sets how many times a second GLContextDelegate.update_geometry() is
        called, to animate; 0 or None stops calling it.  Stop it before the
        window is destroyed.
        '''
        if not fps:
            if self.fps_ticker is not None:
                self.fps_ticker.stop()
                self.fps_ticker = None
            return

        interval = 1. / fps
        if self.fps_ticker is None:
            self.fps_ticker = periodic.Ticker(interval, self._ticker_fired)
        else:
            self.fps_ticker.interval = interval

    def _ticker_fired(self):
        '''
        Called on the ticker's thread.  Asks for a tick on the GUI thread,
        unless one is already waiting there, so that ticks can't pile up
        while the GUI thread is busy.
        '''
        if not self._tick_pending:
            self._tick_pending = True
            self._post_tick()

    def _post_tick(self):
        '''
        Arranges for _tick() to be called on the GUI thread.  Called from
        another thread.
        '''
        raise NotImplementedError

    def mark_dirty(self):
        '''
        Asks for a paint, unless one is pending already.  A pending paint
        draws every change made before it has done the deferred work, so
        only changes made after that ask for another.  May be called from
        any thread.
        '''
        if not self._paint_pending:
            self._paint_pending = True
            self._post_paint()

    def _post_paint(self):
        '''
        Arranges for the context to be painted on the GUI thread.  Called
        from any thread.
        '''
        raise NotImplementedError

    def _clear_paint_pending(self):
        self._paint_pending = False

    def _process_deferred(self):
        '''
        Does the deferred work, as a paint does before it draws.  Once none
        is left, changes ask for a paint again.  Work left for later, by a
        call that kept deferring more, gets a paint of its own.
        '''
        if not self._event_queue.process(
                on_empty=self._clear_paint_pending):
            self._paint_pending = False
            self.mark_dirty()

    def _tick(self):
        self._tick_pending = False
        t = time.monotonic()
        if self.frame_time_0 is None:
            self.frame_time_0 = t
        self.frame_time = t - self.frame_time_0
        if self.delegate.update_geometry():
            self.mark_dirty()

    def _defer(self, func, *args, **kwargs):
        self._event_queue.enqueue(func, *args, **kwargs)
        self.mark_dirty()

    def _init_ctx(self, opengl_context, ctx_w, ctx_h, fb_w, fb_h, mouse_x,
                  mouse_y):
        '''
        Called by the native window manager (or whatever is creating contexts)
        with the context bound to the current thread and handing us some
        parameters that the rest of the tree will need.
        '''
        self.opengl_context = opengl_context
        assert self.is_active()

        self.ctx_w, self.ctx_h = ctx_w, ctx_h
        self.fb_w, self.fb_h = fb_w, fb_h
        self.mvp = matrix.ortho(0, self.ctx_w, 0, self.ctx_h, -1, 1)

        self.mouse_x = mouse_x
        self.mouse_y = mouse_y

        self._init_gl()
        self._tree_init_new_gl_children()

    def _init_gl(self):
        '''
        Called by the native window manager (or whatever is creating contexts)
        with the context bound to the current thread.  This is where you should
        initialize OpenGL state.
        '''
        self.programs.load()

        if self.msaa is not None:
            GL.glEnable(GL.GL_MULTISAMPLE)

        GL.glClearColor(1, 1, 1, 1)
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA,
                               GL.GL_ZERO, GL.GL_ONE)

    def _paint_gl(self):
        '''
        This is called when the OS has decided that the window needs to be
        redrawn, for instance due to a window resize event.  We must always
        repaint the window since everything should be considered invalidated.
        '''
        assert self.is_active()

        self._process_deferred()

        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_STENCIL_BUFFER_BIT)
        self._stencil_id = 0

    def _next_stencil_id(self):
        '''
        Returns a stencil value that nothing has drawn with since the stencil
        buffer was last cleared.  An artist that must not cover any pixel twice
        draws only where the stencil isn't its ID and writes its ID as it goes.
        The buffer is cleared once per frame and again whenever the 8-bit IDs
        run out.
        '''
        if self._stencil_id == 255:
            GL.glClear(GL.GL_STENCIL_BUFFER_BIT)
            self._stencil_id = 0
        self._stencil_id += 1
        return self._stencil_id

    def _update_ratios(self):
        self.r_w = self.fb_w / self.ctx_w if self.ctx_w else 0
        self.r_h = self.fb_h / self.ctx_h if self.ctx_h else 0

    def _resize_gl_ctx(self, w, h):
        '''
        Called by the native window manager when the OpenGL context changes
        size.  The values are dimensions in window manager context coordinates.
        '''
        assert self.is_active()
        self.ctx_w, self.ctx_h = w, h
        self.mvp = matrix.ortho(0, self.ctx_w, 0, self.ctx_h, -1, 1)
        self._update_ratios()

    def _resize_gl_fb(self, w, h):
        '''
        Called by the native window manager when the OpenGL framebuffer changes
        size.  The values are the dimensions in framebuffer coordinates and
        take into count things like a Retina display which has twice as many
        pixels in each dimension compares to the window manager coordinates.
        '''
        assert self.is_active()
        self.fb_w, self.fb_h = w, h
        self._update_ratios()

    def _handle_mouse_moved(self, x, y):
        self.mouse_x, self.mouse_y = x, y
        for p in self.plots:
            p.handle_mouse_moved(x, y)
        self.delegate.handle_mouse_moved(self.find_plot(x, y), x, y)

    def _handle_mouse_button_callback(self, x, y, button, action, mods):
        plot = self.find_plot(x, y)
        if action == constants.MOUSE_BUTTON_PRESS:
            mbs = MouseButtonState(plot, button, x, y, mods)
            self.mouse_button_state[button] = mbs
            if plot:
                plot.handle_mouse_down(mbs)
            self.delegate.handle_mouse_down(mbs)
        elif action == constants.MOUSE_BUTTON_RELEASE:
            mbs = self.mouse_button_state.get(button)
            if mbs:
                if mbs.plot:
                    mbs.plot.handle_mouse_up(mbs)
                self.mouse_button_state[button] = None
            self.delegate.handle_mouse_up(mbs, x, y)

    def _handle_mouse_scrolled(self, x, y, dx, dy, mods):
        plot = self.find_plot(x, y)
        if plot:
            plot.handle_mouse_scrolled(x, y, dx, dy, mods)

    def _handle_key_event(self, x, y, key, action):
        key_mod_mask = constants.KEY_TO_MODIFIER_MAP.get(key, 0)
        if action == constants.KEY_PRESS:
            self._modifier_mask |= key_mod_mask
            if key == ' ':
                p = self.find_plot(x, y)
                if p:
                    p.snap_bounds()
            else:
                self.delegate.handle_key_press(key)
        else:
            self._modifier_mask &= ~key_mod_mask

    def add_label(self, *args, font=None, **kwargs):
        font = font or self.faces.vera(12)
        return FlexLabel(self, *args, font=font, **kwargs)

    def add_plot(self, bounds=111, **kwargs):
        '''
        Adds a rectangular plot to the window.  The bounds value selects the
        position of the plot and can have one of the following formats:

            HWP - a set of 3 integers encoded either as a 3-digit decimal
                  number with H, W, P in the hundreds, tens and ones positions,
                  respectively, or as a 3-tuple (H, W, P).  H and W divide the
                  window space into a grid of height H and width W and P
                  selects the grid cell numbered from 1 to H*W left-to-right
                  and then top-to-bottom.

            HWR - a 3-tuple (H, W, (r0, r1)) where the H and W values are the
                  same as HWP format but the plot rectangle will have the
                  bounds of the smallest rectangle that fully encloses both the
                  grid cells at positions r0 and r1.

            (x0, y0, x1, y1) - a 4-tuple specifying the bottom-left and top-
                  right positions of the bounding rectangle, expressed as a
                  fraction from 0 to 1 which scaled with the dimensions of the
                  enclosing window.

        The limits 4-tuple can be used to specify the (x0, y0, x1, y1) data
        limits that the plot will initially be looking at.

        The colors parameter can specify a list of (R, G, B, A) colors to cycle
        through for each new curve added to the plot, as floating-point values
        from 0 to 1.

        The max_h_ticks and max_v_ticks parameters can be used to specify the
        maximum number of ticks to display on the plot, which can be useful to
        limit spam on smaller plots.

        The aspect parameter can be either Plot.ASPECT_NONE or
        Plot.ASPECT_SQUARE, the latter which enforces the plot's data view
        edges so that squares in the data space are rendered as squares in the
        screen space.
        '''
        p = Plot(self, bounds=_bounds(bounds), **kwargs)
        self.plots.append(p)
        return p

    def set_plot_bounds(self, plot, bounds, **kwargs):
        plot.bounds = _bounds(bounds, **kwargs)
        plot._handle_resize()

    def find_plot(self, x, y):
        for p in self.plots:
            if p.visible and p.x <= x < p.x + p.w and p.y <= y < p.y + p.h:
                return p
        return None
