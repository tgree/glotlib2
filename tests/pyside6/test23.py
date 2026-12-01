import sys
import time

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent

import glotlib2.pyside6
import glotlib2
from glotlib2 import matrix


# Taring with series transforms.  Three slowly drifting pressure readings sit
# a fraction of a PSI apart, so their drift is too small to see.  Press 't' to
# tare them: each series is shifted so that its leftmost visible point is
# drawn at 0, and the drift since then shows.  Panning re-tares to the new
# left edge.  The shift is a per-series transform applied on the GPU, so
# zooming in until the noise fills the plot should still draw cleanly.
#
# Taring is animated over TARE_SECS, in screen space: every point moves in a
# straight line at a steady speed from where it is drawn untared to where it
# is drawn once tared.  Each state remembers the vertical bounds it had when
# it was last left, panned or zoomed or not, and returns to them; the first
# time, it snaps vertically to its data instead.  Pressing 't' mid-animation
# reverses from wherever the animation got to.  Panning during the animation
# keeps its progress and re-places the series for the new left edge.  Press
# 'v' to snap vertically: fit the vertical bounds to the visible data, as the
# space bar would, without moving horizontally.
N         = 2000
BASELINES = (14.70, 14.85, 14.60)
TARE_SECS = 0.25


class App(glotlib2.GLContextDelegate):
    def __init__(self):
        self.w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 23',
                                         delegate=self)
        self.plot  = self.w.ctx.add_plot(limits=(0, 14.5, N, 15))
        self.label = self.w.ctx.add_label((0.01, 0.01), '')
        self.plot.set_x_label("'t': toggle taring; 'v': snap vertically")

        rng  = np.random.default_rng(23)
        X    = np.arange(N, dtype=float)
        adds = (self.plot.add_lines, self.plot.add_steps, self.plot.add_lines)
        self.data = []
        for baseline, add in zip(BASELINES, adds):
            drift = np.cumsum(rng.normal(scale=5e-5, size=N))
            Y     = baseline + drift + rng.normal(scale=2e-5, size=N)
            s     = add(X=X, Y=Y)
            self.data.append((s, X, Y))
        self.data[2][0].point_width = 3

        # The tare's progress is t in [0, TARE_SECS].  It moves at 1 s/s
        # towards TARE_SECS while taring (direction +1) and towards 0 while
        # untaring (-1), starting from anchor_t at anchor_time.  s is
        # t / TARE_SECS as of the latest animation frame; everything drawn
        # in that frame uses it.
        self.direction   = -1
        self.anchor_t    = 0
        self.anchor_time = time.monotonic()
        self.s           = 0
        self.animating   = False

        # The vertical bounds to show untared and tared, as (bottom, top),
        # saved when last leaving each state.  None means snap vertically to
        # the data as it would be drawn in that state.
        self.untared_view = None
        self.tared_view   = None

        # The latest vertical bounds: those the animation last asked for, or
        # the plot's own once they change, e.g. by panning.
        self.view = (self.plot.y_axis.min, self.plot.y_axis.max)

        # Ticks call update_geometry(), which steps the animation while one
        # is running and costs next to nothing otherwise.
        self.w.ctx.set_fps(60)

        self.update_label()

    def update_label(self):
        self.label.set_text('Taring %s' % ('on' if self.direction > 0
                                           else 'off'))

    def end_t(self):
        return TARE_SECS if self.direction > 0 else 0

    def tare_t(self, now):
        t = self.anchor_t + self.direction * (now - self.anchor_time)
        return min(max(t, 0), TARE_SECS)

    def leftmost(self, X):
        # The leftmost visible point is the first at or after the left edge.
        # A step series draws each point's value back to the previous point,
        # so the same point gives the step visible at the left edge.  Past
        # the end of the data, hold the last point.
        return min(np.searchsorted(X, self.plot.x_axis.min), len(X) - 1)

    def snap_y(self, tared):
        '''
        Returns the vertical bounds that fit the visible data, untared or
        fully tared, with the margin the space bar's snap leaves, or None if
        no data is visible.
        '''
        l, r = self.plot.x_axis.min, self.plot.x_axis.max
        b, t = np.inf, -np.inf
        for _, X, Y in self.data:
            V = Y[(X >= l) & (X <= r)]
            if tared:
                V = V - Y[self.leftmost(X)]
            if len(V):
                b = min(b, V.min())
                t = max(t, V.max())
        if b >= t:
            return None
        m = (t - b) * 0.025
        return (b - m, t + m)

    def end_views(self):
        '''
        Returns the untared and tared views as (bottom, height) pairs.
        '''
        U = self.untared_view or self.snap_y(False) or self.view
        T = self.tared_view or self.snap_y(True) or U
        return [(b, t - b) for b, t in (U, T)]

    def view_at(self, s):
        '''
        Returns the view, as (bottom, top), that the animation shows when it
        is a fraction s of the way from untared to tared.
        '''
        # A point at y is drawn at height (y - b) / h within a view, so
        # moving every point in a straight line on screen moves 1 / h in a
        # straight line too.  The view's bottom only sets the tick labels:
        # each series' shift places it on screen.
        (bu, hu), (bt, ht) = self.end_views()
        b = bu + s * (bt - bu)
        h = 1 / ((1 - s) / hu + s / ht)
        return b, b + h

    def place(self):
        '''
        Sets each series' transform for the animation's progress and the
        view now shown.
        '''
        animating = self.animating
        if animating:
            (bu, hu), (bt, ht) = self.end_views()
            b, t = self.plot.y_axis.min, self.plot.y_axis.max
            v1   = -bt / ht

        for s, X, Y in self.data:
            y0 = Y[self.leftmost(X)]
            if animating:
                # v is the height of the leftmost point within the view, from
                # 0 at the bottom to 1 at the top.  Move it from where it is
                # drawn untared to where 0 is drawn tared, and shift the
                # series so that it is drawn there in the view now shown.
                v0    = (y0 - bu) / hu
                v     = v0 + self.s * (v1 - v0)
                shift = b + v * (t - b) - y0
            elif self.s == 0:
                s.set_transform(None)
                continue
            else:
                shift = -y0
            s.set_transform(matrix.translate(0, shift, dtype=np.float64))

    def animate(self):
        # Moving the view calls handle_plot_view_moved(), which places the
        # series in the view actually shown, so the view and the shifts
        # can't get out of step.
        t      = self.tare_t(time.monotonic())
        self.s = t / TARE_SECS
        if t == self.end_t():
            self.animating = False
        self.view = self.view_at(self.s)
        self.plot.set_y_lim(*self.view)

    def handle_plot_view_moved(self, plot):
        if plot is not self.plot:
            return

        # Once fully untared, the last call clears the transforms.
        self.view = (self.plot.y_axis.min, self.plot.y_axis.max)
        if (self.s > 0 or self.animating or
                self.data[0][0].transform is not None):
            self.place()

    def handle_key_press(self, key):
        if key in ('t', 'T'):
            self.toggle_taring()
        elif key in ('v', 'V'):
            self.snap_vertically()

    def snap_vertically(self):
        # The animation sets the vertical bounds itself until it ends.
        if self.animating:
            return
        view = self.snap_y(self.s == 1)
        if view:
            self.view = view
            self.plot.set_y_lim(*view)

    def toggle_taring(self):
        # Bring the animation up to date first: its last frame may not have
        # run yet even though its time is up.  Then work from the progress
        # it reached and the view it asked for, since the plot's axes only
        # catch up with set_y_lim() when it next draws.
        if self.animating:
            self.animate()
        now  = time.monotonic()
        t    = self.s * TARE_SECS
        view = self.view
        # Leaving a state: remember its view to come back to.
        if t == 0:
            self.untared_view = view
        elif t == TARE_SECS:
            self.tared_view = view

        self.anchor_t    = t
        self.anchor_time = now
        self.direction   = -self.direction
        self.update_label()
        self.animating = True
        self.animate()

    def update_geometry(self):
        if self.animating:
            self.animate()
        return False


def main():
    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv)
    app = App()
    app.w.show()
    rc = q_app.exec()
    app.w.ctx.set_fps(0)
    app.w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
