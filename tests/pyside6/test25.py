import argparse
import collections
import resource
import sys
import time

import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent, QTimer

import glotlib2.pyside6
import glotlib2


# Deferred work in a window that gets no paints.  Qt doesn't paint a window
# that is minimized, covered or behind the lock screen, so the work glotlib2
# defers to the next paint must be done without one, or it piles up for as
# long as the window stays hidden.  This minimizes the window and, every
# 5 ms, appends a point to a plain and a sorted-X series, follows them with
# set_x_lim() and changes a label, as an app recording sensors does.  Once a
# second it prints the paints so far, the deferred calls waiting and the
# peak RSS, then restores the window after --seconds and checks that the
# queue stayed short.
#
# With --manual it doesn't minimize the window: cover it, minimize it or
# lock the screen yourself, and watch the queue while it's hidden.
N0          = 20000
APPEND_MS   = 5
QUEUE_LIMIT = 200


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20


class App:
    def __init__(self, args):
        self.args = args
        self.w    = glotlib2.pyside6.Window(600, 400, name='PySide6 Test 25')
        self.ctx  = self.w.ctx
        self.plot = self.ctx.add_plot()
        X0, Y0    = np.arange(float(N0)), np.zeros(N0)
        self.s1   = self.plot.add_lines(X=X0, Y=Y0)
        self.s2   = self.plot.add_lines(X=X0, Y=Y0, sorted_x=True)
        self.lbl  = self.ctx.add_label((0.02, 0.02), '')
        self.n    = N0
        self.t0   = time.monotonic()
        self.paints  = 0
        self.longest = 0
        self.timers  = []

        orig_paint = self.ctx._paint_gl

        def paint():
            self.paints += 1
            orig_paint()
        self.ctx._paint_gl = paint

    def queued(self):
        return len(self.ctx._event_queue.queue)

    def report(self, label):
        kinds = collections.Counter(
            getattr(c.func, '__qualname__', repr(c.func))
            for c in self.ctx._event_queue.queue)
        print('%5.1f s %-9s paints=%5d queue=%6d maxrss=%7.1f MB '
              'minimized=%d %s'
              % (time.monotonic() - self.t0, label, self.paints,
                 self.queued(), rss_mb(), self.w.qt_window.isMinimized(),
                 dict(kinds.most_common(3))), flush=True)

    def every(self, ms, fn):
        t = QTimer()
        t.timeout.connect(fn)  # pylint: disable=no-member
        t.start(ms)
        self.timers.append(t)

    def append(self):
        y = np.sin(self.n / 50)
        self.s1.append_x_y_data([float(self.n)], [y])
        self.s2.append_x_y_data([float(self.n)], [y])
        self.plot.set_x_lim(self.n - 5000, self.n)
        self.lbl.set_text('n=%d' % self.n)
        self.n += 1
        self.longest = max(self.longest, self.queued())

    def start(self):
        self.report('shown')
        if not self.args.manual:
            self.w.qt_window.showMinimized()
        QTimer.singleShot(500, self.start_appending)

    def start_appending(self):
        self.report('appending')
        self.every(APPEND_MS, self.append)
        self.every(1000, lambda: self.report('appending'))
        if not self.args.manual:
            QTimer.singleShot(int(self.args.seconds * 1000), self.restore)

    def restore(self):
        for t in self.timers:
            t.stop()
        self.w.qt_window.showNormal()
        QTimer.singleShot(700, self.finish)

    def finish(self):
        self.report('restored')
        ok = self.longest < QUEUE_LIMIT
        print('Longest queue while hidden: %d (%s)'
              % (self.longest, 'OK' if ok else 'FAILED: it grew'))
        QApplication.exit(0 if ok else 1)

    def shutdown(self):
        for t in self.timers:
            t.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=float, default=6)
    parser.add_argument('--manual', action='store_true')
    args = parser.parse_args()

    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv[:1])
    app = App(args)
    app.w.show()
    QTimer.singleShot(1000, app.start)
    rc = q_app.exec()
    app.shutdown()
    app.w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
