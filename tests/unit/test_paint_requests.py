import unittest
from unittest import mock

try:
    from PySide6.QtCore import qInstallMessageHandler
    from glotlib2.pyside6.gl_widget import GLWidget
    from .test_pyside6_drain import app_instance
except ImportError:
    GLWidget = None

from glotlib2.gl_object import GLObject

from .fakes import gl_free_paints


class Redrawer(GLObject):
    '''
    A GL object that changes something while it is drawn, after the
    deferred work is done, so the context must be drawn again.
    '''
    def _paint_gl(self):
        self.ctx.mark_dirty()


@unittest.skipIf(GLWidget is None, 'PySide6 is not installed')
class TestPySide6PaintRequests(unittest.TestCase):
    '''
    A change to a PySide6 context posts a request for a paint to the GUI
    thread.  The widget here records the posts instead of delivering them,
    and paints when the test says, without GL: the offscreen platform has
    none.
    '''
    def setUp(self):
        app_instance()

        # The offscreen platform warns that it can't do OpenGL.
        prev = qInstallMessageHandler(lambda *args: None)
        try:
            self.w = GLWidget(None)
        finally:
            qInstallMessageHandler(prev)
        self.ctx = self.w.ctx
        self.ctx.opengl_context = object()

        patcher = mock.patch('glotlib2.pyside6.gl_context.QMetaObject')
        self.qmo = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.w.deleteLater()

    def posts(self):
        return [c.args[1] for c in self.qmo.invokeMethod.call_args_list
                if c.args[0] is self.w].count('request_paint')

    def paint(self):
        with gl_free_paints(self.ctx):
            self.w.paintGL()

    def nop(self):
        pass

    @unittest.expectedFailure
    def test_one_post_per_paint(self):
        # An app following its data moves every tick label on each tick,
        # deferring hundreds of calls: they need only one paint.
        for _ in range(100):
            self.ctx._defer(self.nop)
        self.assertEqual(self.posts(), 1)

    @unittest.expectedFailure
    def test_no_post_while_painting(self):
        # Work deferred while a paint does the deferred work, as when a
        # view change moves the tick labels, is done by that paint and
        # needs no other.  Changes made after the paint need one.
        self.ctx._defer(self.ctx._defer, self.nop)
        self.assertEqual(self.posts(), 1)
        self.paint()
        self.assertEqual(self.posts(), 1)
        self.assertEqual(len(self.ctx._event_queue.queue), 0)

        self.ctx._defer(self.nop)
        self.assertEqual(self.posts(), 2)
        self.paint()
        self.ctx.mark_dirty()
        self.assertEqual(self.posts(), 3)

    def test_post_while_drawing(self):
        # A change made while the context is drawn, after the deferred work
        # is done, may be drawn too late: it needs another paint.
        Redrawer(self.ctx)
        self.paint()
        n = self.posts()
        self.paint()
        self.assertEqual(self.posts(), n + 1)


if __name__ == '__main__':
    unittest.main()
