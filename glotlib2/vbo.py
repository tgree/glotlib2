import math
import threading
from ctypes import c_void_p

import numpy as np
from OpenGL import GL


def ceil_pow2(v):
    return (1 << math.ceil(math.log2(v)))


def _merge_ranges(ranges):
    '''
    Returns the non-empty (lo, hi) ranges in ranges, sorted, with those that
    overlap or touch merged.
    '''
    merged = []
    for lo, hi in sorted(r for r in ranges if r[0] < r[1]):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
        else:
            merged.append((lo, hi))
    return merged


class BaseVBO:
    '''
    A hardware VBO holding (x, y) vertices in float32 format.  Subclasses
    say how many vertices there are and supply them, from lo to hi, when
    they are uploaded.

    Changes are uploaded at the next paint, which reads the vertices as
    they are then: the VBO remembers one range of vertices to upload and
    defers a single upload for it, however many changes are made first.
    '''
    def __init__(self, ctx, gl_type):
        # Model fields.
        self.ctx         = ctx
        self.gl_type     = gl_type
        self.ncomponents = 2    # Always (x, y) for now.
        self.capacity    = 0
        self.reserved    = 0

        # The range of vertices to upload, or None, and whether an upload is
        # deferred.
        self._lock         = threading.Lock()
        self._dirty        = None
        self._flush_queued = False

        # Data fields.
        self.vbo = None

    def __len__(self):
        raise NotImplementedError

    def _data(self, lo, hi):
        '''
        Returns the vertices from lo to hi (exclusive), as a float32 array
        of (x, y) rows.
        '''
        raise NotImplementedError

    def _keep_range(self):
        '''
        Returns the (lo, hi) range of vertices worth keeping when the GL
        buffer grows; the rest are left unset.
        '''
        return 0, len(self)

    def _init_gl(self):
        '''
        Allocate the GL buffer and set its initial data.  Leaves the buffer
        bound to GL_ARRAY_BUFFER.
        '''
        self.vbo = GL.glGenBuffers(1)
        self._upload_now(*self._keep_range())

    def _free_gl(self):
        '''
        Deletes the GL buffer.  Later updates are ignored.
        '''
        GL.glDeleteBuffers(1, [self.vbo])
        self.vbo      = None
        self.capacity = 0

    def reserve(self, n):
        '''
        Makes the GL buffer hold exactly n vertices, at the next paint, if
        it holds fewer.  It grows from there as usual if it has to.
        '''
        self.reserved = n
        if self.capacity < n:
            self._queue_flush()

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
        self._queue_flush()

    def _queue_flush(self):
        '''
        Defers _flush() to the next paint, unless it already is.
        '''
        with self._lock:
            if self._flush_queued:
                return
            self._flush_queued = True
        self.ctx._defer(self._flush)

    def _flush(self):
        '''
        Uploads the vertices marked dirty, as they are now, after enlarging
        the GL buffer if it has to be.
        '''
        with self._lock:
            self._flush_queued = False
            dirty, self._dirty = self._dirty, None
        lo, hi = dirty or (0, 0)
        self._upload_now(lo, min(hi, len(self)))

    def _upload_now(self, lo, hi):
        '''
        Writes the vertices from lo to hi (exclusive) to the GL buffer.  If
        the buffer can't hold all the vertices, or the number reserved, it
        is enlarged first, to the number reserved or else twice what is
        needed, and the vertices in _keep_range() are written to it again.
        Does nothing once the buffer has been freed.  The context must be
        active.
        '''
        if self.vbo is None:
            return

        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vbo)

        ranges = [(lo, hi)]
        n      = len(self)
        if self.capacity < max(n, self.reserved):
            if self.reserved >= n:
                self.capacity = self.reserved
            else:
                self.capacity = ceil_pow2(n)
            GL.glBufferData(GL.GL_ARRAY_BUFFER,
                            4 * self.ncomponents * self.capacity,
                            None, self.gl_type)
            klo, khi = self._keep_range()
            ranges.append((klo, min(khi, n)))

        for r0, r1 in _merge_ranges(ranges):
            offset = 4 * self.ncomponents * r0
            size   = 4 * self.ncomponents * (r1 - r0)
            GL.glBufferSubData(GL.GL_ARRAY_BUFFER, offset, size,
                               self._data(r0, r1))

    def _attrib_pointer(self, unit, offset=0):
        GL.glVertexAttribPointer(unit, self.ncomponents, GL.GL_FLOAT,
                                 GL.GL_FALSE, 0, c_void_p(offset))


class VBO(BaseVBO):
    '''
    This class holds a set of (x, y) vertices in float32 format, bound to a
    hardware VBO.
    '''
    def __init__(self, ctx, vertices, gl_type=GL.GL_DYNAMIC_DRAW):
        super().__init__(ctx, gl_type)
        self.vertices = np.array(vertices, dtype=np.float32)

    def __len__(self):
        return len(self.vertices)

    def _data(self, lo, hi):
        return self.vertices[lo:hi]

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


class StaticVBO(VBO):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, gl_type=GL.GL_STATIC_DRAW, **kwargs)


class DynamicVBO(VBO):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, gl_type=GL.GL_DYNAMIC_DRAW, **kwargs)


class SeriesVBO(BaseVBO):
    '''
    The VBO of a series' vertices.  It keeps no copy of them: it holds only
    their number, and gets them from the series as they are uploaded, from
    data(lo, hi), which returns the vertices from lo to hi normalized as
    float32.  keep_range() returns the range of vertices worth uploading
    again when the GL buffer grows.
    '''
    def __init__(self, ctx, n, data, keep_range,
                 gl_type=GL.GL_DYNAMIC_DRAW):
        super().__init__(ctx, gl_type)
        self.n       = n
        self._source = data
        self._keep   = keep_range

    def __len__(self):
        return self.n

    def _data(self, lo, hi):
        return self._source(lo, hi)

    def _keep_range(self):
        return self._keep()

    def resize(self, n):
        '''
        Sets the number of vertices.  Mark those that change dirty.
        '''
        self.n = n
