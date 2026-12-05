import unittest

from glotlib2.label import Label

from .fakes import FakeContext, FakeFont


def make_label(text):
    ctx   = FakeContext()
    label = Label(ctx, (10, 20), text, font=FakeFont())
    ctx.deferred.clear()
    return ctx, label


def run_deferred(ctx):
    '''
    Does the work deferred to the next frame, as a paint would.
    '''
    deferred = ctx.deferred[:]
    ctx.deferred.clear()
    for f, args, kwargs in deferred:
        f(*args, **kwargs)


class TestLabel(unittest.TestCase):
    def test_set_text(self):
        for text in ('', '1.5'):
            with self.subTest(text=text):
                ctx, label = make_label(text)
                label.set_text('2.25')
                self.assertEqual(label.font.nlayouts, 2)
                self.assertEqual(label.text, '2.25')
                self.assertEqual(label.width, 4 * FakeFont.CHAR_W)
                self.assertEqual(len(label.vertices), 4 * 6)
                self.assertEqual([d[0] for d in ctx.deferred],
                                 [label._upload_vertices])

    def test_set_text_unchanged(self):
        # An app with several plots sharing an x axis, scrolling 20 times a
        # second, sets every tick label's text on each scroll, though few
        # of them change: those must not lay out or upload anything again.
        for text in ('', '1.5'):
            with self.subTest(text=text):
                ctx, label = make_label(text)
                vertices   = label.vertices
                mvp        = label.mvp
                label.set_text(text)
                self.assertEqual(label.font.nlayouts, 1)
                self.assertIs(label.vertices, vertices)
                self.assertIs(label.mvp, mvp)
                self.assertEqual(ctx.deferred, [])

    def test_set_pos(self):
        _, label = make_label('1.5')
        label.set_pos((30.7, 40.2))
        run_deferred(label.ctx)
        self.assertEqual(label.pos, (30, 40))
        self.assertEqual(label.mvp[0, 3], 30)
        self.assertEqual(label.mvp[1, 3], 40)

    @unittest.expectedFailure
    def test_set_pos_unchanged(self):
        # Tick labels are also moved on each scroll, mostly to where they
        # already are: that must not compute their matrix again.
        _, label = make_label('1.5')
        mvp      = label.mvp
        label.set_pos((10.6, 20.3))
        run_deferred(label.ctx)
        self.assertEqual(label.pos, (10, 20))
        self.assertIs(label.mvp, mvp)
