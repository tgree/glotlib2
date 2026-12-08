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
    @unittest.expectedFailure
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
