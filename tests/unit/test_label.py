import unittest
from unittest import mock

import glotlib2.label
from glotlib2.label import FlexLabel, Label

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

    def test_set_pos_unchanged(self):
        # Tick labels are also moved on each scroll, mostly to where they
        # already are: that must not defer anything or compute their matrix
        # again.
        ctx, label = make_label('1.5')
        mvp        = label.mvp
        label.set_pos((10.6, 20.3))
        self.assertEqual(ctx.deferred, [])
        run_deferred(ctx)
        self.assertEqual(label.pos, (10, 20))
        self.assertIs(label.mvp, mvp)

        label.set_pos((30, 40))
        label.set_pos((30.5, 40.5))
        self.assertEqual(len(ctx.deferred), 1)

    def test_set_pos_back(self):
        # A label moved back before an earlier move is done goes back.
        ctx, label = make_label('1.5')
        label.set_pos((30, 40))
        label.set_pos((10, 20))
        run_deferred(ctx)
        self.assertEqual(label.pos, (10, 20))

    def test_set_pos_after_placing(self):
        # A plot places the tick labels it doesn't use directly; they can
        # then be moved back.
        ctx, label = make_label('1.5')
        label.pos = (0, 0)
        label.set_pos((10, 20))
        run_deferred(ctx)
        self.assertEqual(label.pos, (10, 20))

    def test_set_pos_between_moves(self):
        # A label moved back to where an earlier move took it, while a later
        # move is still deferred, goes back there.
        ctx, label = make_label('1.5')
        label.set_pos((30, 40))
        label.set_pos((50, 60))
        f, args, kwargs = ctx.deferred.pop(0)
        f(*args, **kwargs)
        label.set_pos((30, 40))
        run_deferred(ctx)
        self.assertEqual(label.pos, (30, 40))

    def test_flex_label_set_pos(self):
        # A FlexLabel is placed when it is first drawn, and can then be
        # moved to where it was made.
        ctx = FakeContext()
        ctx.ctx_w, ctx.ctx_h = 200, 100
        label = FlexLabel(ctx, (0.5, 0.5), '1.5', font=FakeFont())
        ctx.deferred.clear()
        with mock.patch.object(glotlib2.label, 'GL'):
            label._init_gl()
        self.assertEqual(label.pos, (100, 50))
        label.set_pos((0, 0))
        run_deferred(ctx)
        self.assertEqual(label.pos, (0, 0))
