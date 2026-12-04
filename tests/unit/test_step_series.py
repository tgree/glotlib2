import unittest

import numpy as np

from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import SortedXStepSeries

from .fakes import FakePlot


CLASSES = (StepSeries, SortedXStepSeries)


def step_vertices(X, Y):
    '''
    Returns the vertices a step series should draw through for the points
    (X, Y): each point, then the step at its X up or down to the next point's
    Y.  After a NaN point there is no step: its vertex is NaN as well, so the
    line starts again at the next point.
    '''
    X = np.asarray(X, dtype=np.float64)
    Y = np.asarray(Y, dtype=np.float64)
    V = np.empty((2 * len(X) - 1, 2))
    V[0::2, 0] = X
    V[0::2, 1] = Y
    V[1::2, 0] = X[:-1]
    V[1::2, 1] = np.where(np.isnan(Y[:-1]), np.nan, Y[1:])
    return V


def make_series(cls, X, Y):
    X = np.asarray(X, dtype=np.float64)
    Y = np.asarray(Y, dtype=np.float64)
    return cls(FakePlot(), np.column_stack((X, Y)))


class TestStepSeries(unittest.TestCase):
    X = np.arange(6, dtype=np.float64)
    Y = np.array([10, 11, 13, 12, 15, 14], dtype=np.float64)

    def check(self, s, X, Y):
        np.testing.assert_array_equal(s.vertices, step_vertices(X, Y))
        self.assertEqual(s.npoints(), len(X))

    def test_new(self):
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__):
                self.check(make_series(cls, self.X, self.Y), self.X, self.Y)

    def test_set_data(self):
        X2 = self.X + 100
        Y2 = self.Y * 2
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__):
                s = make_series(cls, self.X, self.Y)
                s.set_y_data(Y2)
                self.check(s, self.X, Y2)
                s.set_x_data(X2)
                self.check(s, X2, Y2)
                s.set_x_y_data(self.X[:4], self.Y[:4])
                self.check(s, self.X[:4], self.Y[:4])

    def test_sub_data(self):
        # (index, number of new points): at the start, in the middle, at the
        # end, past the end and appending.
        cases = ((0, 2), (2, 2), (4, 2), (5, 3), (6, 2))
        for cls in CLASSES:
            for index, n in cases:
                with self.subTest(cls=cls.__name__, index=index, n=n):
                    s  = make_series(cls, self.X, self.Y)
                    nX = np.arange(index, index + n, dtype=np.float64)
                    nY = 20.0 + np.arange(n)
                    s.sub_x_y_data(index, nX, nY)
                    X = np.concatenate((self.X[:index], nX,
                                        self.X[index + n:]))
                    Y = np.concatenate((self.Y[:index], nY,
                                        self.Y[index + n:]))
                    self.check(s, X, Y)

    @unittest.expectedFailure
    def test_nan_gap(self):
        # A NaN point marks a gap, as a recording does when a sensor
        # disconnects: no step may lead from it to the next point.
        Yn = self.Y.copy()
        Yn[2] = np.nan
        for cls in CLASSES:
            with self.subTest(cls=cls.__name__, how='new'):
                self.check(make_series(cls, self.X, Yn), self.X, Yn)

            with self.subTest(cls=cls.__name__, how='set_y_data'):
                s = make_series(cls, self.X, self.Y)
                s.set_y_data(Yn)
                self.check(s, self.X, Yn)

            with self.subTest(cls=cls.__name__, how='set_x_y_data'):
                s = make_series(cls, self.X, self.Y)
                s.set_x_y_data(self.X, Yn)
                self.check(s, self.X, Yn)

            # (old Y, index, new Y): a NaN among the new points, a NaN just
            # before them, and a NaN as the last new point before old ones.
            for Y0, index, nY in ((self.Y, 2, [np.nan, 21.0]),
                                  (Yn, 3, [20.0, 21.0]),
                                  (self.Y, 1, [20.0, np.nan])):
                with self.subTest(cls=cls.__name__, how='sub_x_y_data',
                                  index=index, nY=nY):
                    s  = make_series(cls, self.X, Y0)
                    nX = self.X[index:index + len(nY)]
                    s.sub_x_y_data(index, nX, nY)
                    Y = Y0.copy()
                    Y[index:index + len(nY)] = nY
                    self.check(s, self.X, Y)

            with self.subTest(cls=cls.__name__, how='append'):
                s = make_series(cls, self.X[:3], self.Y[:3])
                s.append_x_y_data([3.0], [np.nan])
                s.append_x_y_data([4.0, 5.0], [15.0, 14.0])
                Y = np.concatenate((self.Y[:3], [np.nan, 15.0, 14.0]))
                self.check(s, self.X, Y)
