import math
import threading
from ctypes import c_void_p

import numpy as np
from OpenGL import GL


def ceil_pow2(v):
    return (1 << math.ceil(math.log2(v)))


class VBO:
    '''
    This class holds a set of (x, y) vertices in float32 format, bound to a
    hardware VBO.

    Changes are uploaded at the next paint, which reads the vertices as
    they are then: the VBO remembers one range of vertices to upload and
    defers a single upload for it, however many changes are made first.
    '''
    def __init__(self, ctx, vertices, gl_type=GL.GL_DYNAMIC_DRAW):
        # Model fields.
        self.ctx         = ctx
        self.vertices    = np.array(vertices, dtype=np.float32)
        self.gl_type     = gl_type
        self.ncomponents = 2    # Always (x, y) for now.
        self.capacity    = 0

        # The range of vertices to upload, or None, and whether an upload is
        # deferred.
        self._lock         = threading.Lock()
        self._dirty        = None
        self._flush_queued = False

        # Data fields.
        self.vbo = None

    def __len__(self):
        return len(self.vertices)

    def set_x_data(self, X):
        '''
        Replaces the first component of all vertices with the specified X
        values, which must have as many elements as the length of the current
        vertices list.  Alternatively, X may be a scalar instead of an array
        and that value will be assigned to all vertices.
        '''
        self.vertices[:, 0] = X
        self._mark_dirty(0, len(self))

    def set_y_data(self, Y):
        '''
        Replaces the seconds component of all vertices with the specified Y
        values, which must have as many elements as the length of the current
        vertices list.  Alternatively, Y may be a scalar instead of an array
        and that value will be assigned to all vertices.
        '''
        self.vertices[:, 1] = Y
        self._mark_dirty(0, len(self))

    def set_x_y_data(self, X, Y):
        '''
        Replaces the VBO with completely new X and Y data, which may have
        different length than the existing data.  The backing buffer remains at
        its current capacity.
        '''
        self.vertices = np.column_stack((
            np.asarray(X, dtype=np.float32),
            np.asarray(Y, dtype=np.float32)
        ))
        self._mark_dirty(0, len(self))

    def sub_x_y_data(self, index, X, Y):
        '''
        Substitutes X and Y components starting at the specified index.  The
        data will be extended if the data to be substituted in goes past the
        end of the existing data.
        '''
        assert len(X) == len(Y)
        assert index <= len(self.vertices)
        sub_data = np.column_stack((
            np.asarray(X, dtype=np.float32),
            np.asarray(Y, dtype=np.float32)
        ))
        self.vertices = np.concatenate((
            self.vertices[:index],
            sub_data,
            self.vertices[index + len(X):]
        ))
        self._mark_dirty(index, index + len(X))

    def _set_x_y_data_now(self, X, Y):
        '''
        As set_x_y_data(), but uploads the data at once instead of deferring
        it, so the context must be active.
        '''
        self.vertices = np.column_stack((
            np.asarray(X, dtype=np.float32),
            np.asarray(Y, dtype=np.float32)
        ))
        self._upload_now(0, len(self))

    def _sub_x_y_data_now(self, index, X, Y):
        '''
        Replaces the vertices from index on with X and Y, which must not go
        past the end, and uploads them at once instead of deferring it, so
        the context must be active.
        '''
        self.vertices[index:index + len(X), 0] = X
        self.vertices[index:index + len(X), 1] = Y
        self._upload_now(index, index + len(X))

    def _init_gl(self):
        '''
        Allocate the GL buffer and set its initial data.  Leaves the buffer
        bound to GL_ARRAY_BUFFER.
        '''
        self.vbo = GL.glGenBuffers(1)
        self._upload_now(0, len(self))

    def _free_gl(self):
        '''
        Deletes the GL buffer.  Later updates are ignored.
        '''
        GL.glDeleteBuffers(1, [self.vbo])
        self.vbo      = None
        self.capacity = 0

    def _mark_dirty(self, lo, hi):
        '''
        Arranges for the vertices from lo to hi (exclusive) to be uploaded at
        the next paint, along with any others not yet uploaded.
        '''
        if lo >= hi:
            return
        with self._lock:
            if self._dirty is not None:
                lo = min(lo, self._dirty[0])
                hi = max(hi, self._dirty[1])
            self._dirty = (lo, hi)
            if self._flush_queued:
                return
            self._flush_queued = True
        self.ctx._defer(self._flush)

    def _flush(self):
        '''
        Uploads the vertices marked dirty, as they are now.
        '''
        with self._lock:
            self._flush_queued = False
            dirty, self._dirty = self._dirty, None
        if dirty is not None:
            self._upload_now(dirty[0], min(dirty[1], len(self)))

    def _upload_now(self, lo, hi):
        '''
        Writes the vertices from lo to hi (exclusive) to the GL buffer,
        enlarging it first if it can't hold them all.  Does nothing once the
        buffer has been freed.  The context must be active.
        '''
        if self.vbo is None:
            return

        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)

        # Enlarge the VBO and copy it all in if necessary.
        n = len(self)
        if self.capacity < n:
            self.capacity = ceil_pow2(n)
            GL.glBufferData(GL.GL_ARRAY_BUFFER,
                            4 * self.ncomponents * self.capacity,
                            None, self.gl_type)
            lo, hi = 0, n

        # Sub in the new data.
        if lo < hi:
            offset = 4 * self.ncomponents * lo
            size   = 4 * self.ncomponents * (hi - lo)
            GL.glBufferSubData(GL.GL_ARRAY_BUFFER, offset, size,
                               self.vertices[lo:hi])

    def _attrib_pointer(self, unit, offset=0):
        GL.glVertexAttribPointer(unit, self.ncomponents, GL.GL_FLOAT,
                                 GL.GL_FALSE, 0, c_void_p(offset))


class StaticVBO(VBO):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, gl_type=GL.GL_STATIC_DRAW, **kwargs)


class DynamicVBO(VBO):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, gl_type=GL.GL_DYNAMIC_DRAW, **kwargs)
