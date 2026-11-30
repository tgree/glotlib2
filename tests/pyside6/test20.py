import sys

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent

import glotlib2.pyside6
import glotlib2


# Adding and removing series.  Press 'a' to add a series of random points,
# 's' to add steps, 'r' to remove the oldest series and 'c' to remove them
# all.  Removed series should disappear at once; press space to snap to the
# ones left.
N = 200


class App(glotlib2.GLContextDelegate):
    def __init__(self):
        self.w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 20',
                                         delegate=self)
        self.rng   = np.random.default_rng()
        self.plot  = self.w.ctx.add_plot(limits=(0, -20, N, 20))
        self.label = self.w.ctx.add_label((0.01, 0.01), '')
        self.plot.set_x_label("'a': add lines, 's': add steps, "
                              "'r': remove oldest, 'c': remove all")
        for _ in range(3):
            self.add_series(self.plot.add_lines)

    def add_series(self, add):
        X = np.arange(N)
        Y = np.cumsum(self.rng.normal(size=N))
        add(X=X, Y=Y)
        self.update_label()

    def update_label(self):
        self.label.set_text('%u series' % len(self.plot.series))

    def handle_key_press(self, key):
        if key == 'a':
            self.add_series(self.plot.add_lines)
        elif key == 's':
            self.add_series(self.plot.add_steps)
        elif key == 'r' and self.plot.series:
            self.plot.remove_series(self.plot.series[0])
        elif key == 'c':
            for s in list(self.plot.series):
                self.plot.remove_series(s)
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
