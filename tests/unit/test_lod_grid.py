import bisect
import math
import unittest
from unittest import mock

import numpy as np

import glotlib2.plot
from glotlib2 import matrix

from .fakes import FakeWindow, fake_gl
from .test_lod import check_reduction, make_data, vbo_keys


def grid_columns(s):
    '''
    Returns (a, b, bounds), as test_lod.view_columns() does, for the series
    drawn in its plot's view snapped to the plot's grid: the vertices from
    a up to b are those in the whole columns that reach a margin past the
    view on either side, and those from bounds[i] up to bounds[i + 1] fall
    in column i.  The columns are split at the drawn view's pixel edges
    and centres, or both, as for test_lod.TestColumnEdges.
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


class Recorder:
    '''
    Stands in for the GL module in glotlib2.plot, the plot's border and a
    graph artist, and records the MVP matrix the artist was drawn with.
    '''
    def __init__(self):
        self.mvp32s = []

    def glViewport(self, *args):
        pass

    def draw(self, _z, mvp32, _resolution):
        self.mvp32s.append(np.array(mvp32, dtype=np.float64))


def paint(plot):
    '''
    Paints the plot, with a Recorder drawn after its series, and returns
    the MVP matrix that it was drawn with.
    '''
    rec = Recorder()
    with mock.patch.object(glotlib2.plot, 'GL', rec), \
            mock.patch.object(plot, 'border_lines', mock.Mock()), \
            mock.patch.object(plot, 'graph_artists', [rec]):
        plot._paint_gl()
    return rec.mvp32s[0]


def slide(plot, px):
    '''
    Moves the plot's view right by px framebuffer pixels, as following
    does, keeping its span give or take float rounding.
    '''
    l, r = plot.x_axis.min, plot.x_axis.max
    d    = px * (r - l) / plot.fb_w
    plot._set_x_lim(l + d, r + d)


class GridTest(unittest.TestCase):
    def setUp(self):
        self.gl  = self.enterContext(fake_gl())
        self.win = FakeWindow(800, 600, 2)

    def add_series(self, plot, n=200000, steps=False, width=1, flip=False,
                   seed=1):
        '''
        Adds a sorted-X series of n points to plot and shows them whole.
        '''
        X, Y = make_data(n, seed)
        add  = plot.add_steps if steps else plot.add_lines
        s    = add(X=X, Y=Y, sorted_x=True, width=width)
        if flip:
            s.set_transform(matrix.translate(X[-1], 0, dtype=np.float64) @
                            matrix.scale(-1, 1, dtype=np.float64))
        plot._set_x_lim(*sorted(s.transformed_vertices()[[0, -1], 0]))
        self.win.drain()
        return s


class TestGrid(GridTest):
    @unittest.expectedFailure
    def test_static_view(self):
        # A new view is drawn where it is.
        plot = self.win.add_plot()
        self.add_series(plot)
        plot._set_x_lim(1000, 5000)
        g = plot._x_grid()
        self.assertEqual((g.k, g.phi), (0, 0))
        self.assertEqual(g.anchor, 1000)
        self.assertAlmostEqual(g.dx * plot.fb_w, 4000)

    @unittest.expectedFailure
    def test_slides(self):
        # Sliding the view keeps the grid: the view is drawn snapped to
        # the nearest whole pixel of it, phi pixels away.
        plot = self.win.add_plot()
        self.add_series(plot)
        u = 0
        for px in (0.3, 0.3, -0.7, 2.25, 0.45, 0.1, 1000.5, -3.2):
            slide(plot, px)
            u += px
            g = plot._x_grid()
            self.assertEqual(g.k, round(u))
            self.assertAlmostEqual(g.phi, u - round(u), places=6)
            self.assertLessEqual(abs(g.phi), 0.5)

    @unittest.expectedFailure
    def test_new_grid(self):
        # A new span, a resize or a new scale factor starts a new grid at
        # the view's left edge.
        plot = self.win.add_plot()
        self.add_series(plot)
        slide(plot, 0.3)
        plot._set_x_lim(plot.x_axis.min, plot.x_axis.max + 1)
        self.assertEqual(plot._x_grid().phi, 0)

        slide(plot, 0.3)
        self.win.ctx_w = 700
        self.win.fb_w  = 1400
        plot._handle_resize()
        self.assertEqual(plot._x_grid().phi, 0)

        slide(plot, 0.3)
        self.win.fb_w = 1050
        self.win.r_w  = 1.5
        plot._handle_resize()
        self.assertEqual(plot._x_grid().phi, 0)

    @unittest.expectedFailure
    def test_shift(self):
        # A plot with a reduced series draws everything in the view
        # snapped to its grid.
        plot = self.win.add_plot()
        self.add_series(plot)
        for px in (0.3, 0.3, -0.25):
            slide(plot, px)
            mvp = paint(plot)
            g   = plot._x_grid()
            xs  = g.anchor + g.k * g.dx
            for x, u in ((xs, -1), (xs + g.dx * plot.fb_w, 1)):
                p = mvp @ plot.rmatrix @ (x, 0, 0, 1)
                self.assertAlmostEqual(p[0], u, delta=1e-5)

    def test_no_shift(self):
        # A plot with no reduced series draws its view where it is.
        plot = self.win.add_plot()
        self.add_series(plot, n=1000)
        slide(plot, 0.3)
        np.testing.assert_array_equal(paint(plot), plot.mvp32)

    @unittest.expectedFailure
    def test_shared_grid(self):
        # The grid stays when a series is reloaded or gets a new width,
        # and plots of the same width that share x share it.
        plot  = self.win.add_plot(bounds=(0, 0, 1, 0.5))
        plot2 = self.win.add_plot(bounds=(0, 0.5, 1, 1),
                                  sharex=plot.x_axis)
        s  = self.add_series(plot)
        s2 = self.add_series(plot2, seed=2)
        slide(plot, 0.3)
        paint(plot)
        paint(plot2)
        phi = plot._x_grid().phi
        self.assertNotEqual(phi, 0)
        self.assertEqual(plot2._x_grid().phi, phi)

        s.set_x_y_data(s.vertices[:, 0].copy(), s.vertices[:, 1] * 2)
        s2.width = 2
        self.win.drain()
        paint(plot)
        paint(plot2)
        self.assertEqual(plot._x_grid().phi, phi)
        self.assertEqual(plot2._x_grid().phi, phi)


class TestGridReduction(GridTest):
    '''
    Checks the reduction drawn after slides against brute force, at the
    snapped view.
    '''
    def check_slides(self, **kwargs):
        plot = self.win.add_plot()
        s    = self.add_series(plot, **kwargs)
        keys = vbo_keys(s)
        for px in (0, 0.3, 0.3, 0.3, -1.4, 7.5, 0.49, -0.2):
            slide(plot, px)
            with self.subTest(px=px, **kwargs):
                s._update_view()
                check_reduction(self, self.gl, s, keys, grid_columns)

    @unittest.expectedFailure
    def test_lines(self):
        for width in (1, 2, 1.5):
            self.check_slides(width=width)

    @unittest.expectedFailure
    def test_steps(self):
        self.check_slides(steps=True)

    @unittest.expectedFailure
    def test_flip(self):
        self.check_slides(flip=True)
        self.check_slides(flip=True, width=1.5)
