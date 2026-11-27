import sys

import numpy as np
from PySide6.QtWidgets import QApplication

import glotlib2.pyside6
import glotlib2


# Thick lines with round points at the joints.  The solid series (bottom)
# and the translucent series (top) should look the same apart from their
# opacity: no darker patches at the joints or ends of the translucent ones,
# while different series still blend where they cross.
WIDTH = 12
X     = np.array([1, 3, 5, 7, 9], dtype=float)
ZIG   = np.array([2, 8, 2, 8, 2], dtype=float)
FLAT  = np.array([5, 5.5, 5, 5.5, 5])


class App(glotlib2.GLContextDelegate):
    def __init__(self):
        self.w = glotlib2.pyside6.Window(600, 700, name='PySide6 Test 18',
                                         delegate=self)

        self.plot = self.w.ctx.add_plot(limits=(0, 0, 10, 20))
        for dy, alpha in ((10, 0.4), (0, 1)):
            self.plot.add_lines(X=X, Y=ZIG + dy, color=(0.1, 0.3, 0.9, alpha),
                                width=WIDTH, point_width=WIDTH)
            self.plot.add_lines(X=X, Y=FLAT + dy,
                                color=(0.9, 0.2, 0.1, alpha),
                                width=WIDTH, point_width=WIDTH)

        self.w.show()


def main():
    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv)
    app = App()  # noqa: F841 # pylint: disable=unused-variable
    q_app.exec()


if __name__ == '__main__':
    main()
