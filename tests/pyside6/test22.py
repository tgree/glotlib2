import sys
import math

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent, QTimer

import glotlib2.pyside6


# Appending to step series.  Every 100 ms a point is appended to a line
# series and to two step series, one that started out empty and one that
# started with a few points.  Both step series should grow along with the
# line, stepping up or down at each new point, with nothing printed to the
# terminal.
X0 = np.arange(5, dtype=float)


def f(x):
    return math.sin(x / 4)


class App:
    def __init__(self):
        self.w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 22')

        self.plot  = self.w.ctx.add_plot(limits=(0, -3.2, 100, 1.2))
        self.lines = self.plot.add_lines(X=X0, Y=[f(x) for x in X0])
        self.steps = self.plot.add_steps(X=X0, Y=[f(x) - 1 for x in X0])
        self.empty = self.plot.add_steps()
        self.plot.set_x_label('Lines; steps; steps that started empty')
        self.x = X0[-1]

        self.timer = QTimer(self.w.qt_window)
        self.timer.timeout.connect(  # pylint: disable=no-member
            self.append_point)
        self.timer.start(100)

    def append_point(self):
        if self.x >= 100:
            self.timer.stop()
            return

        self.x += 1
        y = f(self.x)
        self.lines.append_x_y_data([self.x], [y])
        self.steps.append_x_y_data([self.x], [y - 1])
        self.empty.append_x_y_data([self.x], [y - 2])


def main():
    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv)
    app = App()
    app.w.show()
    rc = q_app.exec()
    app.timer.stop()
    app.w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
