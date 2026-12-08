'''
Benchmarks appending one point at a time to series of different lengths,
without a window: GL calls go to tests.unit.fakes.FakeGL, which copies
what is uploaded.  Run it from the repository root:

    python3 -m tests.bench_appends [--sizes 1e3 1e6] [--appends 200]

For each kind of series and length it prints:
- us/append: the time for one append and the deferred work a paint does
  next, with a sorted-X series showing its last TAIL vertices, after a
  first append.
- peak MB: the most memory one such append and paint allocated at once.
- queued and held MB: after 100 appends with no paint in between, as when
  the window is hidden, the calls waiting for a paint and the memory of
  the arrays they hold.
'''
import argparse
import time
import tracemalloc

import numpy as np

from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import (SortedXMixin, SortedXSeries,
                                      SortedXStepSeries)

from .unit.fakes import FakePlot, fake_gl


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sizes', nargs='+', type=float,
                        default=[1e3, 1e4, 1e5, 1e6])
    parser.add_argument('--appends', type=int, default=200)
    args = parser.parse_args()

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
