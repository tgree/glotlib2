import bisect
import math
import unittest

import numpy as np

from glotlib2 import matrix
from glotlib2.m4_cells import CellGrid

from .fakes import FakeWindow, fake_gl


class TestColumnEdges(unittest.TestCase):
    def edges(self, wpx, ncols=10, flip=False):
        '''
        Returns the column edges inside a view of plot X from 0 to ncols,
        ncols pixels wide, for lines wpx pixels wide, in data X, with the
        transform X = ncols - plot X if flip.
        '''
        a00, a03   = (-1, ncols) if flip else (1, 0)
        grid       = CellGrid.for_plot(0, 1, a00, a03, wpx)
        v_lo, v_hi = (-ncols, 0) if flip else (0, ncols)
        c_lo, c_hi = grid.cell_range(v_lo, v_hi)
        E = grid.edges(np.arange(c_lo, c_hi + 1))
        return E[(E > 0) & (E < ncols)]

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

    def test_offsets_in_order(self):
        # The two offsets in each pixel can come in either order, depending
        # on the width, but the edges are sorted.
        self.check_two_offsets((2.5, 0.6))

    def test_close_offsets(self):
        # However close the two offsets are, a vertex between them covers
        # different pixels than one outside, so they aren't merged.
        self.check_two_offsets((1.004, 2.996))

    def test_flip(self):
        # A flipped series puts its edges at the same distances from the
        # pixel edges, counted from the right.
        for wpx in (1, 2, 1.5):
            with self.subTest(wpx=wpx):
                np.testing.assert_allclose(self.edges(wpx, flip=True),
                                           10 - self.edges(wpx)[::-1])


def make_data(n, seed, gaps=False):
    '''
    Returns X and Y for n points: X increasing with random steps, some of
    them repeated, and Y a random walk, with runs of NaN if gaps.
    '''
    rng = np.random.default_rng(seed)
    dX  = rng.exponential(1, n)
    dX[rng.random(n) < 0.05] = 0
    X   = np.cumsum(dX)
    Y   = np.cumsum(rng.normal(0, 1, n))
    if gaps:
        for i in rng.integers(0, n, 20):
            Y[i:i + rng.integers(1, 3000)] = np.nan
    return X, Y


def vbo_keys(s):
    '''
    Returns the series' vertices as its VBOs hold them, normalized as
    float32, with each (x, y) row as one uint64, so that rows can be
    compared and looked up, NaN included.
    '''
    V   = s.vertices
    N32 = np.column_stack(s._normalize(V[:, 0], V[:, 1])).astype(np.float32)
    return N32.view(np.uint64).ravel()


def drawn_indices(gl, s, keys):
    '''
    Returns the indices of the vertices that the series draws its lines
    through, matching what its line VBO holds to keys, from vbo_keys(), and
    whether it draws them through the reduction.
    '''
    _, line_vbo, first, n = s.lines_to_draw
    drawn = gl.contents(line_vbo.vbo)[first:first + n]
    drawn = np.ascontiguousarray(drawn).view(np.uint64).ravel()
    order = np.argsort(keys, kind='stable')
    pos   = np.searchsorted(keys[order], drawn)
    I     = order[np.minimum(pos, len(order) - 1)]
    assert np.array_equal(keys[I], drawn)

    # Rows can repeat, such as two vertices with NaN Y whose X is the same
    # as float32; they are drawn in order, so take the next one.
    for k in range(1, len(I)):
        while I[k] <= I[k - 1]:
            pos[k] += 1
            I[k]    = order[pos[k]]
            assert keys[I[k]] == drawn[k]
    return I, line_vbo is s.lod_vbo


def grid_columns(s):
    '''
    Returns (a, b, bounds) for the series drawn in its plot's view snapped
    to the plot's grid: the vertices from a up to b are those in the whole
    columns that reach a margin past the view on either side, and those
    from bounds[i] up to bounds[i + 1] fall in column i.  The columns are
    split at the drawn view's pixel edges or centres, or both, as for
    TestColumnEdges.
    '''
    plot   = s.plot
    g      = plot._x_grid()
    ncols  = plot.fb_w
    wpx    = s.width * plot.ctx.r_w
    margin = math.ceil(wpx / 2) + 1
    offs   = sorted(((0.5 + wpx / 2) % 1, (0.5 - wpx / 2) % 1))
    if min(offs[1] - offs[0], 1 - offs[1] + offs[0]) < 1e-6:
        offs = offs[:1]

    U = (np.arange(-margin - 2, ncols + margin + 2)[:, None] + offs).ravel()
    U = U[(U >= U[U <= -margin].max()) & (U <= U[U >= ncols + margin].min())]
    E = g.anchor + (g.k + U) * g.dx
    A = s.transform
    if A is not None:
        E = np.sort((E - A[0][3]) / A[0][0])

    X      = s.vertices[:, 0]
    bounds = np.array([bisect.bisect_left(X, e) for e in E])
    return bounds[0], bounds[-1], bounds


def check_reduction(test, gl, s, keys):
    '''
    Checks, for the unittest.TestCase test, that the series draws its
    lines through the reduction, and that the vertices its line VBO holds
    are those a brute-force reduction picks, column by column, in the
    columns of grid_columns(); keys is from vbo_keys().
    '''
    I, lod = drawn_indices(gl, s, keys)
    test.assertTrue(lod)
    N = len(s.vertices)
    a, b, bounds = grid_columns(s)

    # The vertices just outside, so that lines reach out of the view.
    # Vertices that are the same in the VBO can't be told apart, and
    # are drawn the same, so compare those.
    test.assertTrue(np.all(np.diff(I) > 0))
    if a > 0:
        test.assertEqual(keys[I[0]], keys[a - 1])
        I = I[1:]
    if b < N:
        test.assertEqual(keys[I[-1]], keys[b])
        I = I[:-1]

    # In each column, the first and last vertex, and vertices holding
    # its smallest and largest Y, and nothing else.
    col    = np.searchsorted(bounds, I, side='right') - 1
    cols   = np.flatnonzero(bounds[1:] > bounds[:-1])
    starts = np.flatnonzero(np.diff(col, prepend=-1))
    ends   = np.append(starts[1:], len(I))
    np.testing.assert_array_equal(col[starts], cols)
    test.assertLessEqual((ends - starts).max(), 4)
    np.testing.assert_array_equal(keys[I[starts]], keys[bounds[cols]])
    np.testing.assert_array_equal(keys[I[ends - 1]],
                                  keys[bounds[cols + 1] - 1])

    Y  = s._normalize(s.vertices[:, 0],
                      s.vertices[:, 1])[1].astype(np.float32)
    YI = Y[I]
    Yv = Y[a:b]
    for reduce in (np.fmin.reduceat, np.fmax.reduceat):
        np.testing.assert_array_equal(reduce(YI, starts),
                                      reduce(Yv, bounds[cols] - a))


class TestReduction(unittest.TestCase):
    '''
    Checks the reduction a sorted-X series draws against one computed by
    brute force, column by column.
    '''
    def make_series(self, gl, steps=False, gaps=False, width=1, r=2,
                    bounds=(0, 0, 1, 1), flip=False, seed=1):
        win  = FakeWindow(800, 600, r)
        plot = win.add_plot(bounds=bounds)
        X, Y = make_data(200000, seed, gaps)
        add  = plot.add_steps if steps else plot.add_lines
        s    = add(X=X, Y=Y, sorted_x=True, width=width)
        if flip:
            s.set_transform(matrix.translate(X[-1], 0, dtype=np.float64) @
                            matrix.scale(-1, 1, dtype=np.float64))
        win.drain()
        self.assertTrue(gl.buffers)
        return s

    def views(self, s):
        '''
        Yields after setting the plot's x range to each of a few views of
        the series, in plot X, with the y range left alone.
        '''
        X = s.transformed_vertices()[:, 0]
        l, r = X.min(), X.max()
        w = r - l
        for f0, f1 in ((0, 1), (0.1, 0.35), (0.5, 0.6), (-0.15, 0.15),
                       (0.85, 1.05)):
            s.plot._set_x_lim(l + f0 * w, l + f1 * w)
            yield f0, f1

    def check_views(self, **kwargs):
        with fake_gl() as gl:
            s    = self.make_series(gl, **kwargs)
            keys = vbo_keys(s)
            for view in self.views(s):
                with self.subTest(view=view, **kwargs):
                    s._update_view()
                    check_reduction(self, gl, s, keys)

    def test_lines(self):
        for r in (1, 2):
            for width in (1, 2, 1.5):
                self.check_views(width=width, r=r)

    def test_steps(self):
        for width in (1, 1.5):
            self.check_views(steps=True, width=width)

    def test_gaps(self):
        self.check_views(gaps=True)
        self.check_views(gaps=True, steps=True)

    def test_flip(self):
        self.check_views(flip=True)
        self.check_views(flip=True, width=1.5)

    def test_narrow(self):
        self.check_views(bounds=(0, 0, 0.3, 1), width=1.25)
