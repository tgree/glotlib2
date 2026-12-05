import unittest

from glotlib2.label import Label

from .fakes import FakeContext, FakeFont


def make_label(text):
    ctx   = FakeContext()
    label = Label(ctx, (10, 20), text, font=FakeFont())
    ctx.deferred.clear()
    return ctx, label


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

    @unittest.expectedFailure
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
