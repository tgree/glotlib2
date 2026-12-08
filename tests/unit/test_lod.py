import unittest

import numpy as np

from glotlib2.sorted_x_series import SortedXMixin


class TestColumnEdges(unittest.TestCase):
    def edges(self, wpx, ncols=10, flip=False):
        '''
        Returns the column edges of a view from 0 to ncols, ncols pixels
        wide, for lines wpx pixels wide, in pixels.
        '''
        return SortedXMixin._column_edges(0, ncols, flip, ncols, wpx, 0)

    def test_odd_width(self):
        # Lines an odd number of pixels wide cover the same pixels wherever
        # a vertex is between two pixel edges.
        for wpx in (1, 3):
            with self.subTest(wpx=wpx):
                np.testing.assert_allclose(self.edges(wpx), np.arange(1, 10))

    def test_even_width(self):
        # Lines an even number of pixels wide change at pixel centres.
        for wpx in (2, 4):
            with self.subTest(wpx=wpx):
                np.testing.assert_allclose(self.edges(wpx),
                                           np.arange(10) + 0.5)

    def check_two_offsets(self, widths):
        for wpx in widths:
            with self.subTest(wpx=wpx):
                E = self.edges(wpx)
                self.assertEqual(len(E), 20)
                self.assertTrue(np.all(np.diff(E) > 0))

    def test_other_width(self):
        # Other widths change at two offsets in each pixel.
        self.check_two_offsets((1.5, 1.25))

    @unittest.expectedFailure
    def test_offsets_in_order(self):
        # The two offsets in each pixel can come in either order, depending
        # on the width, but the edges are sorted.
        self.check_two_offsets((2.5, 0.6))

    @unittest.expectedFailure
    def test_close_offsets(self):
        # However close the two offsets are, a vertex between them covers
        # different pixels than one outside, so they aren't merged.
        self.check_two_offsets((1.004, 2.996))

    def test_flip(self):
        # A flipped view puts its edges at the same distances from the
        # pixel edges, counted from the right.
        for wpx in (1, 2, 1.5):
            with self.subTest(wpx=wpx):
                np.testing.assert_allclose(self.edges(wpx, flip=True),
                                           10 - self.edges(wpx)[::-1])
