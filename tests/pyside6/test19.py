import sys
import math

import numpy as np
from PySide6.QtWidgets import QApplication, QLabel, QSplitter
from PySide6.QtCore import Qt, QEvent

import glotlib2.pyside6
import glotlib2


# Plots that get too small to draw.  Drag the splitter handle up until the
# plots disappear (the GLWidget may collapse completely), then back down:
# each plot should vanish once it has no room and come back with the same
# view, with nothing printed to the terminal.  Also try shrinking the window
# and scrolling, panning or pressing space in the plots in between.  The
# middle plot has a square aspect ratio; the top and bottom plots share
# their x axis.
INSTRUCTIONS = ('Drag the splitter up until the plots disappear, then back '
                'down.  Plots should vanish and come back without a crash.')


class MainWindow(QSplitter):
    def __init__(self):
        super().__init__(Qt.Orientation.Vertical)
        self.setWindowTitle('PySide6 Test 19')
        self.resize(700, 700)

        self.gl_widget = glotlib2.pyside6.GLWidget(None)
        self.gl_widget.setMinimumSize(0, 0)
        self.addWidget(self.gl_widget)

        label = QLabel(INSTRUCTIONS)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.addWidget(label)
        self.setChildrenCollapsible(True)
        self.setSizes([600, 100])

        X = np.linspace(0, 2 * math.pi, 201)
        ctx = self.gl_widget.ctx
        self.top = ctx.add_plot(311, limits=(0, -1.1, 2 * math.pi, 1.1))
        self.top.add_lines(X=X, Y=np.sin(X))
        self.top.set_y_label('sin')

        self.mid = ctx.add_plot(312, limits=(-1.5, -1.5, 1.5, 1.5),
                                aspect=glotlib2.constants.ASPECT_SQUARE)
        self.mid.add_lines(X=np.cos(X), Y=np.sin(X))
        self.mid.set_y_label('Square')

        self.bot = ctx.add_plot(313, sharex=self.top.x_axis,
                                limits=(0, -1.1, 2 * math.pi, 1.1))
        self.bot.add_steps(X=X[::10], Y=np.cos(X[::10]))
        self.bot.set_x_label('Shared X')
        self.bot.set_y_label('cos')


def main():
    glotlib2.pyside6.init_backend()
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    rc = app.exec()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
