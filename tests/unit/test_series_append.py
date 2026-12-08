import unittest

import numpy as np

from glotlib2.series import Series
from glotlib2.step_series import StepSeries
from glotlib2.sorted_x_series import SortedXSeries, SortedXStepSeries

from .fakes import FakePlot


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
    @unittest.expectedFailure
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
