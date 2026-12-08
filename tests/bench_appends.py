'''
Benchmarks appending one point at a time to series of different lengths,
without a window: GL calls go to tests.unit.fakes.FakeGL, which copies
what is uploaded.  Run it from the repository root:

    python3 -m tests.bench_appends [--sizes 1e3 1e6] [--appends 200]
    python3 -m tests.bench_appends --follow [--nseries 20] [--sizes 1e6]

For each kind of series and length it prints:
- us/append: the time for one append and the deferred work a paint does
  next, with a sorted-X series showing its last TAIL vertices, after a
  first append.
- peak MB: the most memory one such append and paint allocated at once.
- queued and held MB: after 100 appends with no paint in between, as when
  the window is hidden, the calls waiting for a paint and the memory of
  the arrays they hold.

With --follow it times following instead: nseries sorted-X series of
each length, sampled 4 times a second, in a plot 1600 points wide on a
2x screen, zoomed out to show them whole.  Each frame appends a point to
each series and slides the view by a sample, a fraction of a pixel, then
works out what each series draws.  For each kind of series and length
it prints:
- ms/frame and us/series: the time that takes, in all and per series.
- ranges: the ranges of vertices the min/max pyramid was asked about per
  frame, for all series.
- lod KB: the reduced data uploaded per frame, for all series.
'''
import argparse
import time
import tracemalloc

import numpy as np

from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import (SortedXMixin, SortedXSeries,
                                      SortedXStepSeries)

from .unit.fakes import FakePlot, FakeWindow, fake_gl


CLASSES = (Series, StepSeries, SortedXSeries, SortedXStepSeries)

# The number of vertices a sorted-X series is drawn with, at its end.
TAIL = 1000


def make_series(cls, n):
    X = np.arange(n, dtype=np.float64)
    s = cls(FakePlot(), np.column_stack((X, np.sin(X / 100))),
            color=(0, 0, 0, 1))
    s.plot.ctx.drain()
    return s


def append_and_paint(s, x):
    s.append_x_y_data([x], [0.5])
    s.plot.ctx.drain()
    if isinstance(s, SortedXMixin):
        nv = len(s.vertices)
        s._normalize_vbo_range(max(nv - TAIL, 0), nv)


def held_bytes(deferred):
    arrays = {}
    for _, args, kwargs in deferred:
        for a in list(args) + list(kwargs.values()):
            if isinstance(a, np.ndarray):
                arrays[id(a)] = a.nbytes
    return sum(arrays.values())


def bench(cls, n, nappends):
    with fake_gl():
        s = make_series(cls, n)
        x = float(n)

        # The first append may have to make room, once.
        append_and_paint(s, x)
        x += 1

        t0 = time.perf_counter()
        for _ in range(nappends):
            append_and_paint(s, x)
            x += 1
        dt = (time.perf_counter() - t0) / nappends

        tracemalloc.start()
        append_and_paint(s, x)
        x += 1
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        for _ in range(100):
            s.append_x_y_data([x], [0.5])
            x += 1
        deferred = s.plot.ctx.deferred
        return dt, peak, len(deferred), held_bytes(deferred)


class QueryCounter:
    '''
    Wraps a series' min/max pyramid's query() to count the ranges asked
    about.
    '''
    def __init__(self, s):
        self.n     = 0
        self.query = s.pyramid.query
        s.pyramid.query = self

    def __call__(self, Y, starts, stops):
        self.n += len(starts)
        return self.query(Y, starts, stops)


def bench_follow(cls, n, nseries, nframes):
    with fake_gl() as gl:
        win  = FakeWindow(1600, 1000, 2)
        plot = win.add_plot()
        dt   = 0.25
        X    = np.arange(n) * dt
        rng  = np.random.default_rng(1)
        series = []
        for _ in range(nseries):
            Y = np.cumsum(rng.normal(0, 1, n))
            series.append(plot._add_series(cls, X=X, Y=Y))
        x = X[-1]
        plot._set_x_lim(X[0], x)
        win.drain()
        counters = [QueryCounter(s) for s in series]
        lod_vbos = {s.lod_vbo.vbo for s in series if s.lod_vbo.vbo}

        def frame():
            nonlocal x
            x += dt
            for s in series:
                s.append_x_y_data([x], [rng.normal()])
            plot._set_x_lim(x - (n - 1) * dt, x)
            win.drain()
            for s in series:
                s._update_view()

        # The first frames may have to make room.
        for _ in range(3):
            frame()
        for c in counters:
            c.n = 0
        nuploads = len(gl.uploads)

        t0 = time.perf_counter()
        for _ in range(nframes):
            frame()
        elapsed = (time.perf_counter() - t0) / nframes

        lod = sum(size for name, _, size in gl.uploads[nuploads:]
                  if name in lod_vbos)
        ranges = sum(c.n for c in counters)
        return elapsed, ranges / nframes, lod / nframes


def main_follow(args):
    print('%-18s %9s %9s %10s %8s %8s' % ('series', 'N', 'ms/frame',
                                          'us/series', 'ranges', 'lod KB'))
    for cls in (SortedXSeries, SortedXStepSeries):
        for n in args.sizes:
            n = int(n)
            dt, ranges, lod = bench_follow(cls, n, args.nseries,
                                           args.frames)
            print('%-18s %9d %9.2f %10.1f %8.1f %8.2f' % (
                cls.__name__, n, dt * 1e3, dt * 1e6 / args.nseries, ranges,
                lod / 1e3))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sizes', nargs='+', type=float)
    parser.add_argument('--appends', type=int, default=200)
    parser.add_argument('--follow', action='store_true')
    parser.add_argument('--nseries', type=int, default=20)
    parser.add_argument('--frames', type=int, default=50)
    args = parser.parse_args()

    if args.follow:
        args.sizes = args.sizes or [1e5, 1e6, 1e7]
        main_follow(args)
        return

    args.sizes = args.sizes or [1e3, 1e4, 1e5, 1e6]

    print('%-18s %9s %10s %8s %7s %8s' % ('series', 'N', 'us/append',
                                          'peak MB', 'queued', 'held MB'))
    for cls in CLASSES:
        for n in args.sizes:
            n = int(n)
            dt, peak, queued, held = bench(cls, n, args.appends)
            print('%-18s %9d %10.1f %8.2f %7d %8.1f' % (
                cls.__name__, n, dt * 1e6, peak / 1e6, queued, held / 1e6))


if __name__ == '__main__':
    main()
