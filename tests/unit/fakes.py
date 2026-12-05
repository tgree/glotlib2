import numpy as np


class FakeContext:
    '''
    Stands in for a GLContext: records the GL work a series or label defers
    to the next frame instead of doing it, so that they can be made and
    changed without a window.  It can also be the parent of a GL object.
    '''
    def __init__(self):
        self.deferred = []

    def _defer(self, f, *args, **kwargs):
        self.deferred.append((f, args, kwargs))

    def mark_dirty(self):
        pass

    def _tree_register_new_gl_child(self, child):
        pass


class FakePlot:
    '''
    Stands in for a Plot that a series can belong to, with the identity as
    its renormalization matrix.
    '''
    def __init__(self):
        self.ctx      = FakeContext()
        self.rmatrix  = np.identity(4)
        self.rmatrixi = np.identity(4)


class FakeFont:
    '''
    Stands in for a Font: lays text out as fixed-size cells, one quad per
    character, and counts the layouts it was asked for.
    '''
    CHAR_W = 7
    CHAR_H = 12

    def __init__(self):
        self.nlayouts = 0

    def gen_vertices_left(self, text):
        self.nlayouts += 1
        vertices   = np.zeros((6 * len(text), 2), dtype=np.float32)
        tex_coords = np.zeros((6 * len(text), 2), dtype=np.float32)
        return vertices, tex_coords, self.CHAR_W * len(text), self.CHAR_H
