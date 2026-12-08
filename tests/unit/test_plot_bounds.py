import unittest
from unittest import mock

import glotlib2.plot

from .fakes import FakeWindow


class Recorder:
    '''
    Stands in for the GL module in glotlib2.plot, the plot's border and a
    graph artist, and records, in order, the border being drawn and each
    draw of the artist, with the viewport it was drawn in and the
    resolution it was given.
    '''
    def __init__(self):
        self.viewport = None
        self.events   = []

    def glViewport(self, x, y, w, h):
        self.viewport = (x, y, w, h)

    def draw_border(self):
        self.events.append(('border', self.viewport))

    def draw(self, _z, _mvp32, resolution):
        self.events.append(('artist', self.viewport, tuple(resolution)))


def paint(plot):
    '''
    Paints the plot, with a Recorder as its only graph artist, and returns
    the Recorder.
    '''
    rec    = Recorder()
    border = mock.Mock()
    border.draw.side_effect = rec.draw_border
    with mock.patch.object(glotlib2.plot, 'GL', rec), \
            mock.patch.object(plot, 'border_lines', border), \
            mock.patch.object(plot, 'graph_artists', [rec]):
        plot._paint_gl()
    return rec


class TestPlotBounds(unittest.TestCase):
    def test_viewport_is_plot_rectangle(self):
        # Data is drawn over the whole plot rectangle, which the mouse and
        # tick conversions use, so that a data point is drawn where
        # data_to_context() puts it.
        for r in (1, 2):
            with self.subTest(r=r):
                win  = FakeWindow(800, 600, r)
                plot = win.add_plot()
                plot._set_axes_from_limits(-3, 5, 10, 20)
                rec  = paint(plot)
                draws = [e for e in rec.events if e[0] == 'artist']
                self.assertEqual(len(draws), 1)
                self.assertEqual(draws[0][1],
                                 (plot.x * r, plot.y * r, plot.w * r,
                                  plot.h * r))
                x0, y0 = plot.data_to_context(-3, 10)
                x1, y1 = plot.data_to_context(5, 20)
                self.assertAlmostEqual(x0 * r, draws[0][1][0])
                self.assertAlmostEqual(y0 * r, draws[0][1][1])
                self.assertAlmostEqual((x1 - x0) * r, draws[0][1][2])
                self.assertAlmostEqual((y1 - y0) * r, draws[0][1][3])

    def test_border_over_data(self):
        # The border is drawn last, over the data, which reaches under it.
        win  = FakeWindow(800, 600, 2)
        plot = win.add_plot()
        rec  = paint(plot)
        self.assertEqual([e[0] for e in rec.events], ['artist', 'border'])
        self.assertEqual(rec.events[1][1], (0, 0, win.fb_w, win.fb_h))

    @unittest.expectedFailure
    def test_resolution_from_framebuffer(self):
        # Artists size lines from the resolution they are given, in points.
        # It's the viewport's size in points, so that a line a point wide
        # is r_w framebuffer pixels wide, even when the plot's rectangle
        # isn't a whole number of pixels at a fractional ratio.
        for ctx_w, r in ((800, 1), (800, 2), (801, 1.25), (807, 1.5)):
            with self.subTest(ctx_w=ctx_w, r=r):
                win  = FakeWindow(ctx_w, 600, r)
                plot = win.add_plot(bounds=(0.1, 0.1, 0.9, 0.9))
                rec  = paint(plot)
                _, viewport, resolution = rec.events[0]
                self.assertEqual(viewport[2:], (plot.fb_w, plot.fb_h))
                self.assertAlmostEqual(resolution[0], plot.fb_w / win.r_w)
                self.assertAlmostEqual(resolution[1], plot.fb_h / win.r_h)
