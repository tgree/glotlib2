import tracemalloc
import unittest

import numpy as np

from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import SortedXSeries, SortedXStepSeries

from .fakes import FakePlot, fake_gl


CLASSES = (Series, StepSeries, SortedXSeries, SortedXStepSeries)


def make_series(cls, n):
    X = np.arange(n, dtype=np.float64)
    return cls(FakePlot(), np.column_stack((X, np.sin(X))),
               color=(0, 0, 0, 1))


class TestSubIndex(unittest.TestCase):
    def test_index_outside(self):
        # A point index must be from 0 (the start) to npoints() (append).
        for cls in CLASSES:
            for index in (-1, 6, 100):
                with self.subTest(cls=cls.__name__, index=index):
                    s = make_series(cls, 5)
                    V = s.vertices.copy()
                    with self.assertRaises(ValueError):
                        s.sub_x_y_data(index, [10.0], [1.0])
                    np.testing.assert_array_equal(s.vertices, V)
                    self.assertEqual(s.npoints(), 5)


class TestAppend(unittest.TestCase):
    def test_reuses_vertices(self):
        # Appending a point at a time should move the vertices to a new
        # array only when they fill the one they are in, each time twice
        # as big: about 11 times for 2001 vertices.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__):
                s     = make_series(cls, 1)
                moves = 0
                for x in range(1, 1001):
                    V = s.vertices
                    s.append_x_y_data([float(x)], [0.5])
                    if not np.shares_memory(V, s.vertices):
                        moves += 1
                self.assertLessEqual(moves, 12)

    def test_queues_one_upload(self):
        # While no paint does the deferred work, as when the window is
        # hidden, appends should leave one upload waiting for each buffer,
        # holding no copy of the data.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl():
                s = make_series(cls, 1000)
                s.plot.ctx.drain()
                for x in range(1000, 1100):
                    s.append_x_y_data([float(x)], [0.5])

                deferred = s.plot.ctx.deferred
                owners   = [getattr(f, '__self__', f) for f, _, _ in deferred]
                self.assertEqual(len(owners), len(set(map(id, owners))))
                for _, args, kwargs in deferred:
                    for a in list(args) + list(kwargs.values()):
                        self.assertNotIsInstance(a, np.ndarray)

    def test_allocates_little(self):
        # An append that fits in the room to spare, and the paint after it,
        # should allocate memory for the new points, not for the series.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl():
                s = make_series(cls, 100000)
                s.append_x_y_data([100000.0], [0.5])
                s.plot.ctx.drain()

                tracemalloc.start()
                s.append_x_y_data([100001.0], [0.5])
                s.plot.ctx.drain()
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
                self.assertLess(peak, 64 * 1024)

    def test_uploads_little(self):
        # Each paint after an append should upload the new vertices, or the
        # whole series when its GL buffer grows, twice as big: in all, less
        # than three times the series.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1)
                s.plot.ctx.drain()
                for x in range(1, 2000):
                    s.append_x_y_data([float(x)], [0.5])
                    s.plot.ctx.drain()
                self.assertLess(gl.uploaded(), 3 * 8 * len(s.vertices))


class TestSortedXAppend(unittest.TestCase):
    CLASSES = (SortedXSeries, SortedXStepSeries)

    @unittest.expectedFailure
    def test_tail_uploaded_once(self):
        # With the end of the series in view, appended vertices should be
        # uploaded once, by the paint's deferred work before it draws, not
        # again as the series is drawn.
        for cls in self.CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1000)
                s.plot.ctx.drain()
                nv = len(s.vertices)
                s._normalize_vbo_range(nv - 100, nv)
                for x in range(1000, 1010):
                    s.append_x_y_data([float(x)], [0.5])
                    added = len(s.vertices) - nv
                    nv    = len(s.vertices)

                    before = gl.uploaded()
                    s.plot.ctx.drain()
                    self.assertEqual(gl.uploaded() - before, 8 * added)

                    before = gl.uploaded()
                    s._normalize_vbo_range(nv - 100, nv)
                    self.assertEqual(gl.uploaded(), before)

    @unittest.expectedFailure
    def test_unseen_not_uploaded(self):
        # With the start of the series in view, appended vertices should not
        # be uploaded until they are drawn.
        for cls in self.CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1000)
                s.plot.ctx.drain()
                s._normalize_vbo_range(0, 100)
                before = gl.uploaded()
                for x in range(1000, 1010):
                    s.append_x_y_data([float(x)], [0.5])
                    s.plot.ctx.drain()
                    s._normalize_vbo_range(0, 100)
                self.assertEqual(gl.uploaded(), before)
