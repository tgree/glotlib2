import contextlib
from unittest import mock

import numpy as np

import glotlib2.series
import glotlib2.sorted_x_series
import glotlib2.vbo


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

    def drain(self, max_rounds=8):
        '''
        Does the work deferred to the next frame, as a paint would: in
        rounds, so that work deferred while it runs is done too.
        '''
        for _ in range(max_rounds):
            if not self.deferred:
                return
            deferred, self.deferred = self.deferred, []
            for f, args, kwargs in deferred:
                f(*args, **kwargs)

    def mark_dirty(self):
        pass

    def _tree_register_new_gl_child(self, child):
        pass


class FakePlot:
    '''
    Stands in for a Plot that a series can belong to, with the identity as
    its renormalization matrix.  It has no view, so a series never
    renormalizes on its own.
    '''
    def __init__(self):
        self.ctx      = FakeContext()
        self.rmatrix  = np.identity(4)
        self.rmatrixi = np.identity(4)
        self.mvp      = None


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


class FakeGL:
    '''
    Stands in for the OpenGL module: keeps each buffer's contents, so that a
    test can check what was uploaded, and records each allocation and
    upload.  Vertex array calls do nothing.  Use it through fake_gl().
    '''
    GL_ARRAY_BUFFER = 'GL_ARRAY_BUFFER'
    GL_DYNAMIC_DRAW = 'GL_DYNAMIC_DRAW'
    GL_STATIC_DRAW  = 'GL_STATIC_DRAW'
    GL_FLOAT        = 'GL_FLOAT'
    GL_FALSE        = 0

    NOOPS = ('glBindVertexArray', 'glDeleteVertexArrays',
             'glEnableVertexAttribArray', 'glVertexAttribDivisor',
             'glVertexAttribPointer')

    def __init__(self):
        self.buffers = {}
        self.bound   = {}
        self.names   = 0
        self.allocs  = []   # (buffer, size)
        self.uploads = []   # (buffer, offset, size)

    def __getattr__(self, name):
        if name in FakeGL.NOOPS:
            return lambda *args, **kwargs: None
        raise AttributeError(name)

    def _new_name(self):
        self.names += 1
        return self.names

    def glGenBuffers(self, n):
        assert n == 1
        name = self._new_name()
        self.buffers[name] = bytearray()
        return name

    def glGenVertexArrays(self, n):
        assert n == 1
        return self._new_name()

    def glDeleteBuffers(self, n, names):
        assert n == len(names)
        for name in names:
            del self.buffers[name]

    def glBindBuffer(self, target, name):
        assert name in self.buffers
        self.bound[target] = name

    def glBufferData(self, target, size, data, _usage):
        name = self.bound[target]
        self.buffers[name] = bytearray(size)
        self.allocs.append((name, size))
        if data is not None:
            self.glBufferSubData(target, 0, size, data)

    def glBufferSubData(self, target, offset, size, data):
        name = self.bound[target]
        buf  = self.buffers[name]
        data = np.asarray(data)
        assert data.dtype == np.float32
        raw = np.ascontiguousarray(data).tobytes()
        assert len(raw) == size
        assert 0 <= offset and offset + size <= len(buf)
        buf[offset:offset + size] = raw
        self.uploads.append((name, offset, size))

    def contents(self, name):
        '''
        Returns the vertices that buffer name holds, as float32 (x, y)
        pairs, including any unused capacity at the end.
        '''
        return np.frombuffer(bytes(self.buffers[name]),
                             dtype=np.float32).reshape(-1, 2)

    def uploaded(self):
        '''
        Returns the number of bytes uploaded so far.
        '''
        return sum(size for _, _, size in self.uploads)


@contextlib.contextmanager
def fake_gl():
    '''
    Patches a new FakeGL into the glotlib2 modules that make series and
    their buffers, and yields it.
    '''
    gl = FakeGL()
    with contextlib.ExitStack() as stack:
        for module in (glotlib2.vbo, glotlib2.series,
                       glotlib2.sorted_x_series):
            stack.enter_context(mock.patch.object(module, 'GL', gl))
        yield gl
