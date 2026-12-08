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
    @unittest.expectedFailure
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

    @unittest.expectedFailure
    def test_border_over_data(self):
        # The border is drawn last, over the data, which reaches under it.
        win  = FakeWindow(800, 600, 2)
        plot = win.add_plot()
        rec  = paint(plot)
        self.assertEqual([e[0] for e in rec.events], ['artist', 'border'])
        self.assertEqual(rec.events[1][1], (0, 0, win.fb_w, win.fb_h))
