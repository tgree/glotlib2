import unittest

import numpy as np

from glotlib2 import matrix

from .fakes import FakeWindow, fake_gl
from .test_lod import check_reduction, make_data, vbo_keys
from .test_lod_grid import slide


class QueryCounter:
    '''
    Wraps a series' min/max pyramid's query() to count the ranges it is
    asked about.
    '''
    def __init__(self, s):
        self.n     = 0
        self.query = s.pyramid.query
        s.pyramid.query = self

    def __call__(self, Y, starts, stops):
        self.n += len(starts)
        return self.query(Y, starts, stops)

    def take(self):
        n, self.n = self.n, 0
        return n


class ReuseTest(unittest.TestCase):
    def setUp(self):
        self.gl       = self.enterContext(fake_gl())
        self.win      = FakeWindow(800, 600, 2)
        self.nuploads = 0

    def add_series(self, plot, n=100000, steps=False, width=1, seed=1):
        '''
        Adds a sorted-X series of n points, sampled 4 times a second, to
        plot, shows them whole and draws it once.
        '''
        X = np.arange(n) * 0.25
        _, Y = make_data(n, seed)
        add  = plot.add_steps if steps else plot.add_lines
        s    = add(X=X, Y=Y, sorted_x=True, width=width)
        plot._set_x_lim(X[0], X[-1])
        self.win.drain()
        self.assertTrue(s._update_view())
        return s

    def update(self, s):
        '''
        Draws the series' plot's next frame, as far as the series goes, and
        returns whether it draws through the reduction.
        '''
        self.win.drain()
        reduced = s._update_view()

        # The first vertex to draw goes to ctypes, which takes only ints.
        self.assertIs(type(s.lines_to_draw[2]), int)
        return reduced


class TestReuse(ReuseTest):
    def test_slide_within_pixel(self):
        # Sliding by less than a pixel of the grid changes no cell.
        plot = self.win.add_plot()
        s    = self.add_series(plot)
        q    = QueryCounter(s)
        for px in (0.2, 0.2, -0.3, -0.3):
            slide(plot, px)
            self.assertTrue(self.update(s))
            self.assertEqual(q.take(), 0)

    def test_slide_by_pixels(self):
        # Sliding by whole pixels only reduces the cells that come into
        # view: one per pixel for a line a pixel wide, two for 1.5.
        for width, per_px in ((1, 1), (1.5, 2)):
            with self.subTest(width=width):
                plot = self.win.add_plot()
                s    = self.add_series(plot, width=width)
                slide(plot, -400)
                self.update(s)
                q = QueryCounter(s)
                for px in (1, 1, 3, -2):
                    slide(plot, px)
                    self.assertTrue(self.update(s))
                    self.assertLessEqual(q.take(), per_px * max(px, 0))

    def test_kept(self):
        # Changes off screen, and those to y alone, reduce nothing again.
        plot = self.win.add_plot()
        s    = self.add_series(plot)
        X    = s.vertices[:, 0]
        q    = QueryCounter(s)
        plot._set_x_lim(X[20000], X[80000])
        self.update(s)
        q.take()
        s.sub_x_y_data(10, X[10:20], np.zeros(10))
        plot._set_y_lim(-5, 5)
        self.assertTrue(self.update(s))
        self.assertEqual(q.take(), 0)

    def test_follow(self):
        # Following zoomed out, each frame appends a point and slides the
        # view by a fraction of a pixel.  The cell it lands in is small
        # enough to reduce from the vertices themselves.
        for steps in (False, True):
            with self.subTest(steps=steps):
                plot = self.win.add_plot()
                s    = self.add_series(plot, steps=steps)
                q    = QueryCounter(s)
                rng  = np.random.default_rng(1)
                for _ in range(50):
                    x = s._point_x()[-1] + 0.25
                    s.append_x_y_data([x], [rng.normal()])
                    plot._set_x_lim(x - (plot.x_axis.max - plot.x_axis.min),
                                    x)
                    self.assertTrue(self.update(s))
                    self.assertEqual(q.take(), 0)

    def lod_bytes(self, s):
        '''
        Returns the bytes uploaded to the series' reduced data since the
        last call.
        '''
        uploads = self.gl.uploads[self.nuploads:]
        self.nuploads = len(self.gl.uploads)
        return sum(size for name, _, size in uploads
                   if name == s.lod_vbo.vbo)

    def test_follow_uploads(self):
        # Following zoomed out uploads only the reduced vertices of the
        # last cell, and a slide by whole pixels only those of the cells
        # that come into view.
        plot = self.win.add_plot()
        s    = self.add_series(plot)
        rng  = np.random.default_rng(1)
        self.lod_bytes(s)
        for _ in range(50):
            x = s._point_x()[-1] + 0.25
            s.append_x_y_data([x], [rng.normal()])
            plot._set_x_lim(x - (plot.x_axis.max - plot.x_axis.min), x)
            self.assertTrue(self.update(s))
            self.assertLessEqual(self.lod_bytes(s), 64)

        slide(plot, -500)
        self.update(s)
        self.lod_bytes(s)
        for px in (1, 1, 3):
            slide(plot, px)
            self.assertTrue(self.update(s))
            self.assertLessEqual(self.lod_bytes(s), 4 * 8 * px + 64)

    def test_rebuilds(self):
        # The cells are reduced afresh after a zoom, a new width, a reload,
        # or a change across the view.
        plot = self.win.add_plot()
        s    = self.add_series(plot)
        X    = s.vertices[:, 0]
        q    = QueryCounter(s)
        ncols = plot.fb_w

        plot._set_x_lim(X[0], X[-1] * 0.9)
        self.assertTrue(self.update(s))
        self.assertGreater(q.take(), ncols)

        s.width = 1.5
        self.assertTrue(self.update(s))
        self.assertGreater(q.take(), ncols)

        s.set_x_y_data(X.copy(), s.vertices[:, 1] + 1)
        self.assertTrue(self.update(s))
        self.assertGreater(q.take(), ncols)

        s.set_y_data(s.vertices[:, 1] * 2)
        self.assertTrue(self.update(s))
        self.assertGreater(q.take(), ncols)


class TestReuseReduction(ReuseTest):
    '''
    Checks the reduction against brute force after random sequences of
    changes to the view and the data.
    '''
    def check(self, s):
        if self.update(s):
            check_reduction(self, self.gl, s, vbo_keys(s))

    def run_ops(self, seed, steps=False):
        rng  = np.random.default_rng(seed)
        plot = self.win.add_plot()
        s    = self.add_series(plot, steps=steps)
        ops  = []
        for _ in range(60):
            op = rng.choice(['slide', 'slide', 'slide', 'pixels', 'append',
                             'append', 'overwrite', 'y', 'renormalize',
                             'hide', 'zoom', 'resize', 'width', 'flip',
                             'reload'])
            ops.append(str(op))
            with self.subTest(seed=seed, steps=steps, ops=ops):
                self.do(op, rng, plot, s)
                self.check(s)

    def do(self, op, rng, plot, s):
        X = s._point_x()
        if op == 'slide':
            slide(plot, rng.uniform(-1.5, 1.5))
        elif op == 'pixels':
            slide(plot, int(rng.integers(-50, 50)))
        elif op == 'append':
            k = int(rng.integers(1, 30))
            s.append_x_y_data(X[-1] + 0.25 * np.arange(1, k + 1),
                              rng.normal(0, 3, k))
        elif op == 'overwrite':
            i = int(rng.integers(0, len(X) - 100))
            k = int(rng.integers(1, 100))
            s.sub_x_y_data(i, X[i:i + k].copy(), rng.normal(0, 3, k))
        elif op == 'y':
            s.set_y_data(s._point_x() * 0 + rng.normal(0, 3, len(X)))
        elif op == 'renormalize':
            l, r = plot.x_axis.min, plot.x_axis.max
            plot._renormalize(l, r, plot.y_axis.min, plot.y_axis.max)
        elif op == 'hide':
            # A hidden series isn't drawn, so it sees the changes made
            # meanwhile all at once.
            s.visible = False
            self.win.drain()
            self.do('append', rng, plot, s)
            self.do('slide', rng, plot, s)
            s.visible = True
        elif op == 'zoom':
            w = (X[-1] - X[0]) * rng.uniform(0.2, 1.2)
            l = X[0] + (X[-1] - X[0]) * rng.uniform(-0.1, 0.8)
            plot._set_x_lim(l, l + w)
        elif op == 'resize':
            self.win.ctx_w = int(rng.integers(500, 900))
            self.win.fb_w  = 2 * self.win.ctx_w
            plot._handle_resize()
        elif op == 'width':
            s.width = float(rng.choice([1, 2, 1.5, 1.25]))
        elif op == 'flip':
            if s.transform is None:
                s.set_transform(matrix.translate(X[-1], 0,
                                                 dtype=np.float64) @
                                matrix.scale(-1, 1, dtype=np.float64))
            else:
                s.set_transform(None)
            T = s.transformed_vertices()[:, 0]
            plot._set_x_lim(T.min(), T.max())
        elif op == 'reload':
            k = int(rng.integers(len(X) // 2, len(X)))
            s.set_x_y_data(X[:k].copy(), rng.normal(0, 3, k))

    def test_lines(self):
        for seed in range(4):
            self.run_ops(seed)

    def test_steps(self):
        self.run_ops(10, steps=True)
