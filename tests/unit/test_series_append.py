import tracemalloc
import unittest

import numpy as np

from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import (SortedXMixin, SortedXSeries,
                                      SortedXStepSeries)

from .fakes import FakePlot, fake_gl


CLASSES = (Series, StepSeries, SortedXSeries, SortedXStepSeries)


def make_series(cls, n):
    X = np.arange(n, dtype=np.float64)
    return cls(FakePlot(), np.column_stack((X, np.sin(X))),
               color=(0, 0, 0, 1))


def paint(s):
    '''
    Does the deferred work, as a paint would, and draws the end of the
    series if it is sorted-X, which uploads what it draws.
    '''
    s.plot.ctx.drain()
    if isinstance(s, SortedXMixin):
        nv = len(s.vertices)
        s._normalize_vbo_range(max(nv - 10, 0), nv)


def points(s):
    '''
    Returns the vertices of the series' data points, as a view.
    '''
    return s.vertices[::2] if isinstance(s, StepSeries) else s.vertices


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

    @unittest.expectedFailure
    def test_pan_back_keeps_both(self):
        # Panning back and forth between the start and the end, as points
        # are appended, should keep both normalized: once the appended
        # vertices have been uploaded, drawing either uploads nothing.
        for cls in self.CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1000)
                s.plot.ctx.drain()
                nv = len(s.vertices)
                s._normalize_vbo_range(nv - 100, nv)
                s._normalize_vbo_range(0, 100)
                for x in range(1000, 1010):
                    s.append_x_y_data([float(x)], [0.5])
                    s.plot.ctx.drain()
                    nv = len(s.vertices)

                    before = gl.uploaded()
                    s._normalize_vbo_range(nv - 100, nv)
                    s._normalize_vbo_range(0, 100)
                    self.assertEqual(gl.uploaded(), before)


class TestDisjointChanges(unittest.TestCase):
    def test_upload_only_changes(self):
        # Changes at two places between paints should be uploaded on their
        # own, not with the vertices between them.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1000)
                s.plot.ctx.drain()
                if isinstance(s, SortedXMixin):
                    s._normalize_vbo_range(0, len(s.vertices))

                del gl.uploads[:]
                for i in (10, 900):
                    s.sub_x_y_data(i, [float(i)], [0.25])
                s.plot.ctx.drain()

                buf    = s.vert_vbo.vbo
                middle = 8 * (len(s.vertices) // 2)
                spans  = [(offset, offset + size)
                          for name, offset, size in gl.uploads if name == buf]
                self.assertEqual(len(spans), 2)
                for lo, hi in spans:
                    self.assertFalse(lo <= middle < hi, msg=(lo, hi))


class TestReload(unittest.TestCase):
    def test_thin_and_regrow(self):
        # Thinning a series by reloading half its points, from its own
        # vertices, and appending back up to the same length should reuse
        # the arrays and the GL buffer it already has.
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s = make_series(cls, 1000)
                s.append_x_y_data([1000.0], [0.5])
                paint(s)
                V      = s.vertices
                allocs = len(gl.allocs)
                for _ in range(3):
                    P = points(s)[::2]
                    expected = P.copy()
                    s.set_x_y_data(P[:, 0], P[:, 1])
                    np.testing.assert_array_equal(points(s), expected)
                    paint(s)
                    x = points(s)[-1, 0]
                    while s.npoints() < 1001:
                        x += 1
                        s.append_x_y_data([x], [0.5])
                        paint(s)
                    self.assertTrue(np.shares_memory(V, s.vertices))
                self.assertEqual(len(gl.allocs), allocs)

    def test_reserve(self):
        # A series given room for N points should never move its data, nor
        # its GL buffer or pyramid, while it holds no more, and then only
        # have exactly that much room.
        N = 1000
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__), fake_gl() as gl:
                s  = make_series(cls, 10)
                nv = 2 * N - 1 if isinstance(s, StepSeries) else N
                s.reserve(N)
                paint(s)
                self.assertEqual(len(s._vbuf), nv)
                V = s.vertices
                if isinstance(s, SortedXMixin):
                    level = s.pyramid.levels[0]
                    minv  = level.minv

                for _ in range(3):
                    x = points(s)[-1, 0]
                    while s.npoints() < N:
                        x += 1
                        s.append_x_y_data([x], [0.5])
                        paint(s)
                    P = points(s)[::8]
                    s.set_x_y_data(P[:, 0], P[:, 1])
                    paint(s)
                    self.assertTrue(np.shares_memory(V, s.vertices))

                allocs = [a for a in gl.allocs if a[0] == s.vert_vbo.vbo]
                self.assertEqual(allocs, [(s.vert_vbo.vbo, 8 * nv)])
                if isinstance(s, SortedXMixin):
                    self.assertIs(s.pyramid.levels[0], level)
                    self.assertIs(level.minv, minv)
                    self.assertEqual(len(minv), nv >> 3)

                # Past N, the series grows as usual.
                x = points(s)[-1, 0]
                while s.npoints() <= N:
                    x += 1
                    s.append_x_y_data([x], [0.5])
                    paint(s)
                self.assertEqual(points(s)[-1, 0], x)
