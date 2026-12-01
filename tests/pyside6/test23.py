import sys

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
N         = 2000
BASELINES = (14.70, 14.85, 14.60)


class App(glotlib2.GLContextDelegate):
    def __init__(self):
        self.w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 23',
                                         delegate=self)
        self.plot   = self.w.ctx.add_plot(limits=(0, 14.5, N, 15))
        self.label  = self.w.ctx.add_label((0.01, 0.01), '')
        self.taring = False
        self.plot.set_x_label("'t': toggle taring")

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

        self.update_label()

    def update_label(self):
        self.label.set_text('Taring %s' % ('on' if self.taring else 'off'))

    def tare(self):
        # The leftmost visible point is the first at or after the left edge.
        # A step series draws each point's value back to the previous point,
        # so the same point gives the step visible at the left edge.  Past
        # the end of the data, hold the last point.
        l = self.plot.x_axis.min
        for s, X, Y in self.data:
            i = min(np.searchsorted(X, l), len(X) - 1)
            s.set_transform(matrix.translate(0, -Y[i], dtype=np.float64))

    def fit_y(self):
        l, r = self.plot.x_axis.min, self.plot.x_axis.max
        b, t = np.inf, -np.inf
        for s, _, _ in self.data:
            V = s.transformed_vertices()
            V = V[(V[:, 0] >= l) & (V[:, 0] <= r)]
            if len(V):
                b = min(b, V[:, 1].min())
                t = max(t, V[:, 1].max())
        if b < t:
            m = (t - b) * 0.05
            self.plot.set_y_lim(b - m, t + m)

    def handle_plot_view_moved(self, plot):
        if plot is self.plot and self.taring:
            self.tare()

    def handle_key_press(self, key):
        if key not in ('t', 'T'):
            return

        self.taring = not self.taring
        if self.taring:
            self.tare()
        else:
            for s, _, _ in self.data:
                s.set_transform(None)
        self.fit_y()
        self.update_label()


def main():
    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv)
    app = App()
    app.w.show()
    rc = q_app.exec()
    app.w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
