import argparse
import collections
import resource
import sys
import time

import glfw
import numpy as np

import glotlib2.glfw
import glotlib2


# The glfw version of tests/pyside6/test25.py: deferred work in a window that
# is iconified.  A tick at 200 Hz appends a point to a plain and a sorted-X
# series, follows them with set_x_lim() and changes a label, as an app
# recording sensors does.  Once a second it prints the paints and buffer
# swaps so far, the longest swap, the deferred calls waiting and the peak
# RSS.  It restores the window after --seconds and fails if the queue grew
# while it was iconified.  The glfw main loop paints whenever something
# changed, hidden or not, and glfw keeps a hidden window's swaps to about
# 60 a second without blocking, so the queue should stay short.
#
# With --manual it doesn't iconify the window: cover it, iconify it or lock
# the screen yourself, and watch the queue while it's hidden.  Close the
# window to stop.
N0          = 20000
FPS         = 200
QUEUE_LIMIT = 200


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20


class App(glotlib2.GLContextDelegate):
    def __init__(self, args):
        self.args = args
        self.w    = glotlib2.glfw.Window(600, 400, name='GLFW Test 13',
                                         delegate=self)
        self.ctx  = self.w.ctx
        self.plot = self.ctx.add_plot()
        X0, Y0    = np.arange(float(N0)), np.zeros(N0)
        self.s1   = self.plot.add_lines(X=X0, Y=Y0)
        self.s2   = self.plot.add_lines(X=X0, Y=Y0, sorted_x=True)
        self.lbl  = self.ctx.add_label((0.02, 0.02), '')
        self.n    = N0
        self.t0   = time.monotonic()
        self.next_report  = 2
        self.paints       = 0
        self.swaps        = 0
        self.longest_swap = 0
        self.longest      = 0
        self.stage        = 'shown'

        orig_paint = self.ctx._paint_gl

        def paint():
            self.paints += 1
            orig_paint()
        self.ctx._paint_gl = paint

        orig_swap = self.w._swap_buffers

        def swap():
            t = time.monotonic()
            orig_swap()
            self.swaps += 1
            self.longest_swap = max(self.longest_swap, time.monotonic() - t)
        self.w._swap_buffers = swap

    def queued(self):
        return len(self.ctx._event_queue.queue)

    def report(self):
        kinds = collections.Counter(
            getattr(c.func, '__qualname__', repr(c.func))
            for c in self.ctx._event_queue.queue)
        iconified = glfw.get_window_attrib(self.w.glfw_window, glfw.ICONIFIED)
        print('%5.1f s %-9s paints=%5d swaps=%5d longest_swap=%5.3f s '
              'queue=%6d maxrss=%7.1f MB iconified=%d %s'
              % (time.monotonic() - self.t0, self.stage, self.paints,
                 self.swaps, self.longest_swap, self.queued(), rss_mb(),
                 iconified, dict(kinds.most_common(3))), flush=True)
        self.longest_swap = 0

    def append(self):
        y = np.sin(self.n / 50)
        self.s1.append_x_y_data([float(self.n)], [y])
        self.s2.append_x_y_data([float(self.n)], [y])
        self.plot.set_x_lim(self.n - 5000, self.n)
        self.lbl.set_text('n=%d' % self.n)
        self.n += 1
        self.longest = max(self.longest, self.queued())

    def update_geometry(self):
        t   = time.monotonic() - self.t0
        end = 1 + self.args.seconds
        if self.stage == 'shown' and t >= 1:
            self.report()
            if not self.args.manual:
                glfw.iconify_window(self.w.glfw_window)
            self.stage = 'appending'
        elif self.stage == 'appending' and t >= end and not self.args.manual:
            self.report()
            glfw.restore_window(self.w.glfw_window)
            self.stage = 'restored'
        elif self.stage == 'restored' and t >= end + 1.5:
            self.report()
            glfw.set_window_should_close(self.w.glfw_window, True)
            self.stage = 'done'

        if self.stage == 'appending':
            self.append()
            if t >= self.next_report:
                self.next_report += 1
                self.report()
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=float, default=6)
    parser.add_argument('--manual', action='store_true')
    args = parser.parse_args()

    glotlib2.glfw.init_backend()
    app = App(args)
    app.ctx.set_fps(FPS)
    glotlib2.glfw.interact()
    app.ctx.set_fps(0)

    ok = app.longest < QUEUE_LIMIT
    print('Longest queue while hidden: %d (%s)'
          % (app.longest, 'OK' if ok else 'FAILED: it grew'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
