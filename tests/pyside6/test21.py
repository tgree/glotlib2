import sys
import math

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent

import glotlib2.pyside6


# Snapping with gaps and empty series.  The sine has gaps made by NaN and
# None values; the other series have no point that can be drawn.  Press
# space to snap to the sine: nothing should be printed to the terminal.
def main():
    glotlib2.pyside6.init_backend()
    app = QApplication(sys.argv)
    w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 21')

    plot = w.ctx.add_plot(limits=(-10, -10, 10, 10))
    X = np.linspace(0, 2 * math.pi, 101)
    Y = list(np.sin(X))
    Y[20:30] = [None] * 10
    Y[60:70] = [math.nan] * 10
    plot.add_lines(X=X, Y=Y, point_width=3)
    plot.add_lines(X=X, Y=[None] * len(X))
    plot.add_lines(X=[math.nan] * 3, Y=[math.nan] * 3)
    plot.add_points(X=[1, 2], Y=[math.inf, math.nan])
    plot.add_steps()
    plot.set_x_label('Press space to snap')

    w.show()
    rc = app.exec()
    w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
