import unittest
from unittest import mock

try:
    from PySide6.QtCore import qInstallMessageHandler
    from glotlib2.pyside6.gl_widget import GLWidget
    from .test_pyside6_drain import app_instance
except ImportError:
    GLWidget = None

try:
    from glotlib2.glfw import backend as glfw_backend
    from glotlib2.glfw.gl_context import GLContext as GLFWContext
except ImportError:
    glfw_backend = None

from glotlib2.gl_object import GLObject

from .fakes import gl_free_paints


class Redrawer(GLObject):
    '''
    A GL object that changes something while it is drawn, after the
    deferred work is done, so the context must be drawn again.
    '''
    def _paint_gl(self):
        self.ctx.mark_dirty()


class FakeGLFWWindow:
    '''
    Stands in for a glfw Window: has a real context, and counts the frames
    shown.
    '''
    def __init__(self):
        self.ctx   = GLFWContext(None)
        self.swaps = 0

    def _swap_buffers(self):
        self.swaps += 1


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

    def test_one_post_per_paint(self):
        # An app following its data moves every tick label on each tick,
        # deferring hundreds of calls: they need only one paint.
        for _ in range(100):
            self.ctx._defer(self.nop)
        self.assertEqual(self.posts(), 1)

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

    def test_post_for_work_left(self):
        # A call that keeps deferring another is cut off after some rounds,
        # and the work left gets a paint of its own.
        def again():
            self.ctx._defer(again)
        self.ctx._defer(again)
        self.paint()
        self.assertEqual(len(self.ctx._event_queue.queue), 1)
        self.assertEqual(self.posts(), 2)

    def test_post_while_drawing(self):
        # A change made while the context is drawn, after the deferred work
        # is done, may be drawn too late: it needs another paint.
        Redrawer(self.ctx)
        self.paint()
        n = self.posts()
        self.paint()
        self.assertEqual(self.posts(), n + 1)


@unittest.skipIf(glfw_backend is None, 'glfw is not installed')
class TestGLFWPaintRequests(unittest.TestCase):
    '''
    A change to a glfw context wakes the main loop, which paints the
    windows that need it.  The test runs the loop's drawing step itself,
    with a stand-in window and without GL, and records the wake-ups.
    '''
    def setUp(self):
        self.w   = FakeGLFWWindow()
        self.ctx = self.w.ctx

        patcher = mock.patch('glotlib2.glfw.gl_context.glfw')
        self.glfw = patcher.start()
        self.addCleanup(patcher.stop)

        patcher = mock.patch.object(glfw_backend, 'WINDOWS', {self.w})
        patcher.start()
        self.addCleanup(patcher.stop)

    def wakes(self):
        return self.glfw.post_empty_event.call_count

    def draw(self):
        '''
        Runs the main loop's drawing step; returns the frames shown so far.
        '''
        with gl_free_paints(self.ctx):
            glfw_backend._draw_windows()
        return self.w.swaps

    def nop(self):
        pass

    def test_one_wake_per_paint(self):
        # Hundreds of calls deferred in a frame need only one paint.
        for _ in range(100):
            self.ctx._defer(self.nop)
        self.assertEqual(self.wakes(), 1)

    def test_no_paint_after_painting(self):
        # Work deferred while a paint does the deferred work is done by that
        # paint and needs no other.  Changes made after the paint need one.
        self.ctx._defer(self.ctx._defer, self.nop)
        self.assertEqual(self.draw(), 1)
        self.assertEqual(self.draw(), 1)
        self.assertEqual(len(self.ctx._event_queue.queue), 0)

        self.ctx._defer(self.nop)
        self.assertEqual(self.draw(), 2)
        self.ctx.mark_dirty()
        self.assertEqual(self.draw(), 3)

    def test_paint_while_drawing(self):
        # A change made while the context is drawn, after the deferred work
        # is done, needs another paint.
        Redrawer(self.ctx)
        n = self.draw()
        self.assertEqual(self.draw(), n + 1)


if __name__ == '__main__':
    unittest.main()
