import unittest

try:
    from PySide6.QtCore import QEventLoop, QTimer, qInstallMessageHandler
    from PySide6.QtWidgets import QApplication
    from glotlib2.pyside6.gl_widget import GLWidget
except ImportError:
    GLWidget = None


def app_instance():
    '''
    Returns the QApplication, made on the offscreen platform if there is
    none yet, so that no window opens.
    '''
    return (QApplication.instance() or
            QApplication(['test', '-platform', 'offscreen']))


def run_events(ms):
    '''
    Runs the Qt event loop for ms milliseconds.
    '''
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def every(ms, fn):
    '''
    Calls fn every ms milliseconds while events run; returns the timer.
    '''
    t = QTimer()
    t.timeout.connect(fn)  # pylint: disable=no-member
    t.start(ms)
    return t


@unittest.skipIf(GLWidget is None, 'PySide6 is not installed')
class TestHiddenDrain(unittest.TestCase):
    '''
    A window that is minimized, covered or behind the lock screen gets no
    paints, so the work deferred to the next paint has to be done without
    one, or it piles up for as long as the window stays hidden.  The
    widget here never gets a paint, or GL: the offscreen platform has
    none, so the test stands in for the GL context and records when the
    widget makes it current.
    '''
    def setUp(self):
        app_instance()

        # The offscreen platform warns that it can't do OpenGL.
        prev = qInstallMessageHandler(lambda *args: None)
        try:
            self.w = GLWidget(None)
        finally:
            qInstallMessageHandler(prev)

        self.calls = []
        self.w.makeCurrent = lambda: self.calls.append('make')
        self.w.doneCurrent = lambda: self.calls.append('done')
        self.ctx = self.w.ctx
        self.ctx.opengl_context = object()

    def tearDown(self):
        self.w.deleteLater()
        run_events(0)

    def work(self):
        self.calls.append('work')

    def queued(self):
        return len(self.ctx._event_queue.queue)

    @unittest.expectedFailure
    def test_drain_without_paint(self):
        # Work deferred while no paint comes is done within a quarter of a
        # second, with the context current.
        self.ctx._defer(self.work)
        self.ctx._defer(self.work)
        run_events(600)
        self.assertEqual(self.calls, ['make', 'work', 'work', 'done'])
        self.assertEqual(self.queued(), 0)

    @unittest.expectedFailure
    def test_steady_deferrals(self):
        # Work deferred every 5 ms, as by an app appending to its series and
        # following them, can't put the drain off: the queue never holds
        # much more than a quarter of a second's worth.
        longest = 0

        def defer():
            nonlocal longest
            self.ctx._defer(self.work)
            longest = max(longest, self.queued())

        t = every(5, defer)
        try:
            run_events(1500)
        finally:
            t.stop()
        self.assertGreater(self.calls.count('make'), 0)
        self.assertLess(longest, 100)

    def test_paint_does_the_work(self):
        # A window that paints does the deferred work as it paints, and is
        # never made current outside a paint.
        def paint():
            self.ctx._event_queue.process()
        self.ctx._tree_paint_gl = paint

        t = every(50, self.w.paintGL)
        try:
            for _ in range(5):
                self.ctx._defer(self.work)
                run_events(100)
        finally:
            t.stop()
        run_events(400)
        self.assertEqual(self.calls, ['work'] * 5)

    def test_no_context_yet(self):
        # Before the widget has a GL context, the work waits for it.
        self.ctx.opengl_context = None
        self.ctx._defer(self.work)
        run_events(600)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.queued(), 1)


if __name__ == '__main__':
    unittest.main()
