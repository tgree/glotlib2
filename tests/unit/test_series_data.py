import unittest

import numpy as np

from glotlib2 import matrix
from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import (SortedXMixin, SortedXSeries,
                                      SortedXStepSeries)

from .fakes import FakePlot, fake_gl
from .test_step_series import step_vertices


CLASSES = (Series, StepSeries, SortedXSeries, SortedXStepSeries)


class Model:
    '''
    The points a series of class cls should hold, kept as plain arrays and
    changed the simplest way.
    '''
    def __init__(self, cls, X, Y):
        self.cls = cls
        self.X   = np.array(X, dtype=np.float64)
        self.Y   = np.array(Y, dtype=np.float64)

    def vertices(self):
        if issubclass(self.cls, StepSeries) and len(self.X):
            return step_vertices(self.X, self.Y)
        return np.column_stack((self.X, self.Y))

    def sub(self, index, X, Y):
        k      = len(X)
        self.X = np.concatenate((self.X[:index], X, self.X[index + k:]))
        self.Y = np.concatenate((self.Y[:index], Y, self.Y[index + k:]))

    def y_range(self, x0, x1):
        keep = (self.X >= x0) & (self.X <= x1) & np.isfinite(self.Y)
        if not keep.any():
            return None
        return float(self.Y[keep].min()), float(self.Y[keep].max())


class RandomOps:
    '''
    Makes random data and changes to it for a series of class cls, keeping
    X sorted for sorted-X series.
    '''
    def __init__(self, cls, seed):
        self.cls    = cls
        self.sorted = issubclass(cls, SortedXMixin)
        self.rng    = np.random.default_rng(seed)

    def ys(self, n):
        Y = self.rng.normal(size=n)
        Y[self.rng.random(n) < 0.1] = np.nan
        return Y

    def xs(self, n, start=0.0):
        '''
        Returns n X values from start up, sometimes repeating one, or in
        any order for an unsorted series.
        '''
        if not self.sorted and self.rng.random() < 0.3:
            return self.rng.normal(size=n) * 10
        steps = self.rng.uniform(0, 1, n)
        steps[self.rng.random(n) < 0.1] = 0
        return start + np.cumsum(steps)

    def sub_xs(self, X, index, k):
        '''
        Returns the X values for k points written from point index on: the
        X of the points they replace, then rising past the end.
        '''
        old = X[index:index + k]
        if not self.sorted and self.rng.random() < 0.3:
            old = self.rng.normal(size=len(old)) * 10
        start = X[-1] if len(X) else 0.0
        return np.concatenate((old, self.xs(k - len(old), start)))


def check_vertices(tc, s, model):
    np.testing.assert_array_equal(s.vertices, model.vertices())
    tc.assertEqual(s.npoints(), len(model.X))


def check_gpu(tc, s, gl):
    '''
    Checks that the series' GL buffer holds its vertices normalized for its
    base: all of them, or for a sorted-X series those it says are, in each
    range of its vbo_valid.
    '''
    V = s.vertices
    ranges = [(0, len(V))]
    if isinstance(s, SortedXMixin):
        ranges = list(s.vbo_valid)
    for lo, hi in ranges:
        tc.assertLessEqual(hi, len(V))
        X, Y = s._normalize(V[lo:hi, 0], V[lo:hi, 1])
        expected = np.column_stack((X, Y)).astype(np.float32)
        np.testing.assert_array_equal(gl.contents(s.vert_vbo.vbo)[lo:hi],
                                      expected)


def random_transform(rng, mixes):
    T = np.identity(4)
    T[0][0] = rng.choice((-1, 1)) * rng.uniform(0.5, 2)
    T[1][1] = rng.choice((-1, 1)) * rng.uniform(0.5, 2)
    T[0][3] = rng.normal() * 100
    T[1][3] = rng.normal() * 100
    if mixes:
        T[0][1] = rng.uniform(-0.5, 0.5)
        T[1][0] = rng.uniform(-0.5, 0.5)
    return T


def step(tc, s, model, ops, gl):
    '''
    Makes one random change to the series and the model, as the app or the
    plot would, then does the deferred work as a paint would.
    '''
    rng = ops.rng
    n   = len(model.X)
    op  = rng.choice(('append', 'append', 'append', 'sub', 'set_x_y',
                      'set_x', 'set_y', 'renormalize', 'transform',
                      'draw'))
    if op == 'append':
        k = int(rng.integers(1, 6))
        X = ops.xs(k, model.X[-1] if n else 0.0)
        Y = ops.ys(k)
        s.append_x_y_data(X, Y)
        model.sub(n, X, Y)
    elif op == 'sub':
        index = int(rng.integers(0, n + 1))
        k     = int(rng.integers(1, 6))
        X     = ops.sub_xs(model.X, index, k)
        Y     = ops.ys(k)
        s.sub_x_y_data(index, X, Y)
        model.sub(index, X, Y)
    elif op == 'set_x_y':
        m = int(rng.integers(0, 2 * n + 4))
        X = ops.xs(m)
        Y = ops.ys(m)
        s.set_x_y_data(X, Y)
        model.X, model.Y = X, Y
    elif op == 'set_x' and n:
        X = ops.xs(n)
        s.set_x_data(X)
        model.X = X
    elif op == 'set_y' and n:
        Y = ops.ys(n)
        s.set_y_data(Y)
        model.Y = Y
    elif op == 'renormalize':
        # As Plot._renormalize() does when the view moves far.
        l, b = rng.normal(size=2) * 50
        r, t = l + rng.uniform(1, 100), b + rng.uniform(1, 100)
        s.plot.rmatrix  = matrix.ortho(l, r, b, t, -1, 1, dtype=np.float64)
        s.plot.rmatrixi = matrix.unortho(l, r, b, t, -1, 1,
                                         dtype=np.float64)
        s.renormalize()
    elif op == 'transform':
        choice = rng.random()
        if choice < 0.2:
            s.set_transform(None)
        else:
            s.set_transform(random_transform(rng, choice < 0.5))
        if rng.random() < 0.5:
            s.renormalize()

    s.plot.ctx.drain()
    if op == 'draw' and isinstance(s, SortedXMixin):
        # As drawing a sorted-X series does for the vertices in view.
        nv = len(s.vertices)
        a  = int(rng.integers(0, nv + 1))
        b  = int(rng.integers(a, nv + 1))
        s._normalize_vbo_range(a, b)

    check_vertices(tc, s, model)
    check_gpu(tc, s, gl)
    if isinstance(s, SortedXMixin) and len(model.X):
        x0, x1 = np.sort(rng.uniform(model.X[0] - 1, model.X[-1] + 1, 2))
        tc.assertEqual(s.y_range(x0, x1), model.y_range(x0, x1))


class TestSeriesData(unittest.TestCase):
    '''
    Changes series at random and checks their vertices, and what they send
    to the GPU, against a model.
    '''
    def test_random_changes(self):
        for cls in CLASSES:
            for seed, n0 in ((1, 0), (2, 1), (3, 20), (4, 300)):
                with self.subTest(cls=cls.__name__, seed=seed), \
                        fake_gl() as gl:
                    ops   = RandomOps(cls, seed)
                    X, Y  = ops.xs(n0), ops.ys(n0)
                    model = Model(cls, X, Y)
                    plot  = FakePlot()
                    V     = np.column_stack((X, Y))
                    s     = cls(plot, V, color=(0, 0, 0, 1))
                    plot.ctx.drain()
                    check_vertices(self, s, model)
                    check_gpu(self, s, gl)
                    for _ in range(150):
                        step(self, s, model, ops, gl)
