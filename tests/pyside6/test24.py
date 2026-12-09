import argparse
import math
import os
import statistics
import sys
import time

import numpy as np
from OpenGL import GL
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtGui import QImage

import glotlib2.pyside6
import glotlib2
from glotlib2.sorted_x_series import LOD_THRESHOLD


# Long time series: by default five noisy sensors read at 4 Hz for 30 days,
# about 10 million points each, in one plot.  The second series has three
# gaps, from hours to days long, each starting with a NaN reading as a
# recording does when a sensor disconnects.  The window title shows how long
# each frame took to draw, measured with glFinish() before and after.  Pan,
# zoom and snap (space bar) as usual; 'v' snaps vertically to the data in
# view and 'l' turns level of detail off and on, to compare.
#
# Options: --days, --rate and --nseries set the data, --steps draws every
# other series as steps, --width sets the line width, --points W draws points
# W wide at each data point too, --msaa N turns on multisampling, --unsorted
# adds the series without sorted_x.  --bench runs a
# fixed set of views, then follows live data for a while, zoomed out and at a
# day, each frame adding a reading to each series and sliding the view by
# one; it prints frame times for each and quits.  --compare draws
# a few views with and without level of detail, prints how many pixels differ
# and quits; with --compare-dir, it also saves the images there.
DAY = 86400


# Where the second series' gaps start and how long they last, as fractions
# of the time span: over 30 days, two days from day 5, 6.5 hours from day
# 15.3 (inside the views --compare and --bench draw) and 3.6 hours from day
# 22.4.
GAPS = ((1 / 6, 1 / 15), (0.511, 0.009), (0.7467, 0.005))


def add_gaps(X, Y, gaps):
    '''
    Returns X and Y with no readings in each of the gaps, given as (start,
    length) fractions of X's span, and a NaN reading at the start of each,
    as a recording does when a sensor disconnects.
    '''
    span = X[-1] - X[0]
    for start, length in gaps:
        g0 = X[0] + span * start
        i0 = np.searchsorted(X, g0)
        i1 = np.searchsorted(X, g0 + span * length)
        X  = np.concatenate((X[:i0], [g0], X[i1:]))
        Y  = np.concatenate((Y[:i0], [np.nan], Y[i1:]))
    return X, Y


def make_data(nseries, days, rate, seed=24):
    '''
    Returns a list of (X, Y) arrays: X in seconds, sampled at about rate Hz
    with a little jitter, and Y a pressure-like reading with a daily cycle,
    a slow drift and noise.  The second series has gaps in it, each marked
    by a NaN reading.
    '''
    rng = np.random.default_rng(seed)
    N   = int(days * DAY * rate)
    X   = np.arange(N, dtype=np.float64) / rate
    X  += rng.uniform(0, 0.1 / rate, size=N)
    data = []
    for i in range(nseries):
        Y  = np.sin(2 * np.pi * X / DAY + i) * 0.05
        Y += np.cumsum(rng.normal(scale=2e-5, size=N))
        Y += rng.normal(scale=0.01, size=N)
        Y += 14.6 + 0.07 * i
        data.append(add_gaps(X, Y, GAPS) if i == 1 else (X, Y))
    return data


class App(glotlib2.GLContextDelegate):
    def __init__(self, args):
        self.args = args
        w, h = args.size
        self.w = glotlib2.pyside6.Window(w, h, name='PySide6 Test 24',
                                         msaa=args.msaa, delegate=self)
        self.plot = self.w.ctx.add_plot()
        self.plot.set_x_label('Seconds')

        t0 = time.monotonic()
        self.data = make_data(args.nseries, args.days, args.rate)
        t1 = time.monotonic()
        print('Generated %u x %u points in %.2f s' %
              (args.nseries, len(self.data[0][0]), t1 - t0))

        kwargs = {} if args.unsorted else {'sorted_x': True}
        self.series = []
        for i, (X, Y) in enumerate(self.data):
            add = (self.plot.add_steps if args.steps and i % 2
                   else self.plot.add_lines)
            self.series.append(add(X=X, Y=Y, width=args.width,
                                   point_width=args.points, **kwargs))
        self.lod = not args.unsorted
        t2 = time.monotonic()
        print('Added series in %.2f s' % (t2 - t1))

        self.paint_times = []
        self.title_avg   = None
        ctx = self.w.ctx
        tree_paint_gl = ctx._tree_paint_gl

        def timed_paint():
            GL.glFinish()
            t0 = time.perf_counter()
            tree_paint_gl()
            GL.glFinish()
            dt = time.perf_counter() - t0
            self.paint_times.append(dt)
            self.show_time(dt)
        ctx._tree_paint_gl = timed_paint

        self.plot.snap_bounds()

    def show_time(self, dt):
        if self.title_avg is None:
            self.title_avg = dt
        self.title_avg += (dt - self.title_avg) * 0.1
        self.w.qt_window.setWindowTitle(
            'PySide6 Test 24: %.1f ms (avg %.1f ms)%s' %
            (dt * 1000, self.title_avg * 1000, '' if self.lod else ', no LOD'))

    def set_lod(self, lod):
        self.lod = lod
        for s in self.series:
            s.lod_threshold = LOD_THRESHOLD if lod else math.inf
        self.w.ctx.mark_dirty()

    def handle_key_press(self, key):
        if key == 'l' and not self.args.unsorted:
            self.set_lod(not self.lod)
        elif key == 'v':
            l, r = self.plot.x_axis.min, self.plot.x_axis.max
            self.plot.set_y_lim(*self.y_lim(l, r))

    def y_lim(self, l, r):
        '''
        Returns vertical limits that hold the data between l and r.
        '''
        b, t = np.inf, -np.inf
        for s, (X, Y) in zip(self.series, self.data):
            if self.args.unsorted:
                i0 = np.searchsorted(X, l)
                i1 = np.searchsorted(X, r, side='right')
                Yv = Y[i0:i1]
                Yv = Yv[~np.isnan(Yv)]
                yr = (Yv.min(), Yv.max()) if len(Yv) else None
            else:
                yr = s.y_range(l, r)
            if yr:
                b = min(b, yr[0])
                t = max(t, yr[1])
        if b >= t:
            return -1, 1
        m = (t - b) * 0.025
        return b - m, t + m

    def set_view(self, l, r):
        self.plot.set_x_lim(l, r)
        self.plot.set_y_lim(*self.y_lim(l, r))

    def bench_views(self):
        '''
        Yields (scenario, setup) pairs: each setup changes the view (or
        not) before a frame is drawn and timed.
        '''
        X0, X1 = self.data[0][0][0], self.data[0][0][-1]
        mid    = (X0 + X1) / 2

        def snap():
            self.plot.snap_bounds()

        def same():
            pass

        yield 'full: snap', snap
        for _ in range(10):
            yield 'full: static', same
        for i in range(30):
            span = X1 - X0
            l    = X0 + span * 0.01 * i
            yield 'full: pan', (lambda l=l, span=span:
                                self.set_view(l, l + span))
        for name, span in (('day', DAY), ('hour', 3600), ('minute', 60)):
            yield '%s: set' % name, (lambda span=span:
                                     self.set_view(mid, mid + span))
            for _ in range(10):
                yield '%s: static' % name, same
            for i in range(30):
                l = mid + span * 0.01 * i
                yield '%s: pan' % name, (lambda l=l, span=span:
                                         self.plot.set_x_lim(l, l + span))
        for i in range(31):
            span = 60 * ((X1 - X0) / 60) ** (i / 30)
            yield 'zoom out', (lambda span=span:
                               self.set_view(mid - span / 2, mid + span / 2))
        for name, span in (('full', X1 - X0), ('day', DAY)):
            for _ in range(30):
                yield 'follow: %s' % name, (lambda span=span:
                                            self.follow(span))

    def follow(self, span):
        '''
        Adds a reading to each series, as live data would, and shows the
        last span seconds.
        '''
        rng = np.random.default_rng(len(self.paint_times))
        t   = 0
        for s in self.series:
            x, y = s.vertices[-1]
            t    = x + 1 / self.args.rate
            s.append_x_y_data([t], [y + rng.normal(scale=0.01)])
        self.plot.set_x_lim(t - span, t)

    def run_bench(self):
        '''
        Draws each view in turn from a timer, so the event loop runs between
        frames, then prints the frame times and quits.
        '''
        views   = self.bench_views()
        results = {}

        def step():
            try:
                name, setup = next(views)
            except StopIteration:
                self.print_results(results)
                QApplication.quit()
                return
            setup()
            # Draw the frame now, into the widget's framebuffer, rather than
            # leave it to Qt, which may merge or skip paints.
            self.paint_times.clear()
            glw = self.w.gl_widget
            glw.makeCurrent()
            glw.paintGL()
            glw.doneCurrent()
            glw.update()
            if self.paint_times:
                results.setdefault(name, []).append(self.paint_times[0])
            QTimer.singleShot(0, step)

        step()

    def grab(self):
        '''
        Draws the window's GL widget and returns its pixels, as an array of
        RGBA rows, and the QImage.
        '''
        img = self.w.gl_widget.grabFramebuffer().convertToFormat(
            QImage.Format.Format_RGBA8888)
        a = np.frombuffer(img.constBits(), dtype=np.uint8)
        a = a.reshape(img.height(), img.bytesPerLine())
        return a[:, :img.width() * 4].reshape(img.height(), img.width(), 4), img

    def run_compare(self):
        '''
        Draws a few views with and without level of detail and prints how
        many pixels differ.
        '''
        X0, X1 = self.data[0][0][0], self.data[0][0][-1]
        mid    = (X0 + X1) / 2
        print('%-8s %10s %10s %8s' % ('view', 'drawn px', 'differ px',
                                      'differ %'))
        for name, span in (('full', None), ('week', 7 * DAY), ('day', DAY),
                           ('hour', 3600), ('minute', 60)):
            if span is None:
                self.plot.snap_bounds()
            else:
                self.set_view(mid, mid + span)
            images = []
            for lod in (True, False):
                self.set_lod(lod)
                images.append(self.grab())
                if self.args.compare_dir:
                    images[-1][1].save(os.path.join(
                        self.args.compare_dir,
                        '%s_%s.png' % (name, 'lod' if lod else 'raw')))
            a, b   = images[0][0], images[1][0]
            drawn  = np.count_nonzero((b[..., :3] != 255).any(axis=2))
            differ = np.count_nonzero((a != b).any(axis=2))
            print('%-8s %10u %10u %8.3f' % (name, drawn, differ,
                                            100 * differ / max(drawn, 1)))
        QApplication.quit()

    def print_results(self, results):
        a = self.args
        print('%u series x %u points, %s, msaa %s, %s' %
              (a.nseries, len(self.data[0][0]),
               'steps and lines' if a.steps else 'lines', a.msaa,
               'unsorted' if a.unsorted else 'sorted_x'))
        print('%-16s %6s %8s %8s %8s' %
              ('scenario', 'frames', 'median', 'p90', 'max'))
        for name, times in results.items():
            ms = sorted(t * 1000 for t in times)
            p90 = ms[min(len(ms) - 1, int(len(ms) * 0.9))]
            print('%-16s %6u %8.1f %8.1f %8.1f' %
                  (name, len(ms), statistics.median(ms), p90, ms[-1]))


def parse_size(s):
    w, h = s.split('x')
    return int(w), int(h)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--days', type=float, default=30)
    parser.add_argument('--rate', type=float, default=4)
    parser.add_argument('--nseries', type=int, default=5)
    parser.add_argument('--steps', action='store_true')
    parser.add_argument('--width', type=float, default=1)
    parser.add_argument('--points', type=float)
    parser.add_argument('--msaa', type=int)
    parser.add_argument('--unsorted', action='store_true')
    parser.add_argument('--size', type=parse_size, default=(1600, 1000))
    parser.add_argument('--bench', action='store_true')
    parser.add_argument('--compare', action='store_true')
    parser.add_argument('--compare-dir')
    args = parser.parse_args()

    glotlib2.pyside6.init_backend(msaa=args.msaa)
    q_app = QApplication(sys.argv[:1])
    app = App(args)
    app.w.show()
    if args.bench:
        QTimer.singleShot(500, app.run_bench)
    elif args.compare:
        QTimer.singleShot(500, app.run_compare)
    rc = q_app.exec()
    app.w.qt_window.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return rc


if __name__ == '__main__':
    sys.exit(main())
