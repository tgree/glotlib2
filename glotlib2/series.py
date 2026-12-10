import numpy as np
from OpenGL import GL
from compact_interval_set import Set

from . import vbo


INSTANCE_GEOMETRY = np.array(
    [[0, -0.5],
     [1, -0.5],
     [1,  0.5],
     [0, -0.5],
     [1,  0.5],
     [0,  0.5],
     ], dtype=np.float32)


def _affine_4x4(T):
    '''
    Returns the 2D affine part of T, a 3x3 or 4x4 matrix, as a 4x4 float64
    matrix that leaves z alone.
    '''
    T = np.asarray(T, dtype=np.float64)
    if T.shape not in ((3, 3), (4, 4)):
        raise ValueError('Transform must be a 3x3 or 4x4 matrix')

    A         = np.identity(4)
    A[:2, :2] = T[:2, :2]
    A[:2, 3]  = T[:2, -1]
    if not np.isfinite(A).all() or np.linalg.det(A[:2, :2]) == 0:
        raise ValueError('Transform must be finite and invertible')
    return A


def _check_index(index, n):
    '''
    Raises ValueError unless index is from 0 to n, where n means the end.
    '''
    if not 0 <= index <= n:
        raise ValueError('Index %d is outside 0 to %d' % (index, n))


class Series:
    '''
    Hardware representation of a data series.  This encodes the vertices into
    hardware buffers using float32 representation and binds the various buffers
    to a single VAO for efficient drawing.

    Setters are provided so that the underlying vertices can be updated
    dynamically by the client.

    A series can also be given an affine transform with set_transform(),
    which the GPU applies as the series is drawn.  The float32 copy of the
    vertices was made with the transform the series had at the time, its
    base.  Changing the transform then only changes the matrix the series is
    drawn with, until it moves the series so far from its base that float32
    loses precision; then the series renormalizes its data to the new
    transform.

    The vertices are kept in an array with room to spare, which doubles in
    size when appends fill it, so that appending takes the same time however
    long the series is.  Change the data from the GUI thread.
    '''
    MIN_LEN = None

    def __init__(self, plot, vertices, color=None, width=1,
                 point_width=None, visible=True):
        self.plot        = plot
        self._vbuf       = None
        self._vertices   = None
        self._set_vertices(vertices)
        self.color       = color
        self.width       = width
        self.point_width = point_width
        self.visible     = visible

        # The transform from data coordinates to plot coordinates, its base
        # (the transform the VBO data was made with) and the delta matrix,
        # which takes the VBO data from the base to the transform in
        # renormalized space, with its inverse.  None means the identity.
        self.transform = None
        self.base      = None
        self.dmatrix   = None
        self.dmatrixi  = None

        # The vertex each line VAO starts drawing from; see _bind_line_vao().
        self.line_vao_first = {}

        self.line_vao  = None
        self.vert_vbo  = vbo.SeriesVBO(plot.ctx, len(self.vertices),
                                       self._vbo_data, self._vbo_keep_range)
        self.geom_vbo  = vbo.StaticVBO(plot.ctx, INSTANCE_GEOMETRY)
        self.point_vao = None

        self.plot.ctx._defer(self._init_gl)

    def _init_gl(self):
        self.vert_vbo._init_gl()
        self.geom_vbo._init_gl()
        self.line_vao = self._make_line_vao(self.vert_vbo)

        self.point_vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(self.point_vao)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.vert_vbo.vbo)
        self.vert_vbo._attrib_pointer(0)
        GL.glEnableVertexAttribArray(0)

        GL.glBindVertexArray(0)

        self.renormalize()

    def _make_line_vao(self, line_vbo):
        '''
        Returns a new VAO that draws lines through the vertices in line_vbo,
        as one instance of INSTANCE_GEOMETRY per segment.  The GL buffers of
        line_vbo and geom_vbo must already exist.
        '''
        vao = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(vao)

        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, line_vbo.vbo)
        line_vbo._attrib_pointer(0)
        GL.glEnableVertexAttribArray(0)
        GL.glVertexAttribDivisor(0, 1)

        line_vbo._attrib_pointer(1, 8)
        GL.glEnableVertexAttribArray(1)
        GL.glVertexAttribDivisor(1, 1)

        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.geom_vbo.vbo)
        self.geom_vbo._attrib_pointer(2)
        GL.glEnableVertexAttribArray(2)
        GL.glVertexAttribDivisor(2, 0)

        GL.glBindVertexArray(0)
        self.line_vao_first[vao] = 0
        return vao

    def _free_gl(self):
        '''
        Deletes the VAOs and VBOs.  Must be called with the context active,
        after _init_gl().
        '''
        GL.glDeleteVertexArrays(2, [self.line_vao, self.point_vao])
        self.line_vao_first.pop(self.line_vao)
        self.line_vao  = None
        self.point_vao = None
        self.vert_vbo._free_gl()
        self.geom_vbo._free_gl()

    @property
    def vertices(self):
        '''
        The series' vertices in data coordinates, an (N, 2) float64 array.
        It is a view of the array they are kept in, which a later change to
        the data may write over or replace, so copy it to keep it; change
        the data through the setters only.
        '''
        return self._vertices

    def _set_vertices(self, V):
        '''
        Replaces the vertices with a copy of V, in an array with no room to
        spare.
        '''
        self._vbuf     = np.array(V, dtype=np.float64).reshape(-1, 2)
        self._vertices = self._vbuf

    def _resize(self, n):
        '''
        Makes the series n vertices long, keeping the first ones.  When it
        grows, the new vertices are not set.  The vertices move to a new
        array, twice as big as needed, only if n doesn't fit.
        '''
        if n > len(self._vbuf):
            m          = min(n, len(self._vertices))
            buf        = np.empty((vbo.ceil_pow2(n), 2))
            buf[:m]    = self._vertices[:m]
            self._vbuf = buf
        self._vertices = self._vbuf[:n]

    def _nvertices(self, npoints):
        '''
        Returns the number of vertices that npoints data points take.
        '''
        return npoints

    def reserve(self, npoints):
        '''
        Makes room for exactly npoints data points, in the series' vertex
        array and GL buffer, if it has less.  While the series has no more
        points than that, appends and reloads with set_x_y_data() then never
        move its data or allocate more for it, and nothing shrinks, so an
        app that keeps its series to a size knows the memory they take: 16
        bytes per vertex, and 8 on the GPU.  Past that, the room doubles as
        usual.  Call it before the series grows that big.
        '''
        nv = self._nvertices(npoints)
        if nv > len(self._vbuf):
            n          = len(self._vertices)
            buf        = np.empty((nv, 2))
            buf[:n]    = self._vertices
            self._vbuf = buf
            self._vertices = buf[:n]
        self.vert_vbo.reserve(nv)

    def show(self):
        self.visible = True
        self.plot.ctx.mark_dirty()

    def hide(self):
        self.visible = False
        self.plot.ctx.mark_dirty()

    def renormalize(self):
        '''
        Recompute the normalization of the data, using the plot's
        renormalization matrix and the series' current transform, which
        becomes its base.  Called to notify us of a change to the matrix
        without any change to the original vertex data.

        This performs the normalization math in float64 format and then
        converts it down to float32 when assigning to the VBO.

        This does not directly update the GL state and is callable without an
        active OpenGL context.
        '''
        self.base     = self.transform
        self.dmatrix  = None
        self.dmatrixi = None
        self._renormalize_vbo()

    def _renormalize_vbo(self):
        '''
        Arranges for the VBO to get the vertices normalized again, for
        renormalize().
        '''
        self.vert_vbo._mark_dirty(0, len(self.vertices))

    def _vbo_data(self, lo, hi):
        '''
        Returns the vertices from lo to hi (exclusive) normalized for the
        current base, as float32, for the VBO to upload.
        '''
        V = self.vertices[lo:hi]
        D = np.empty((len(V), 2), dtype=np.float32)
        D[:, 0], D[:, 1] = self._normalize(V[:, 0], V[:, 1])
        return D

    def _vbo_keep_range(self):
        '''
        Returns a Set of the vertices the VBO should upload again when its
        GL buffer grows: all of them.
        '''
        return Set.from_interval(0, len(self.vertices))

    def _vbo_changed(self, lo, hi):
        '''
        Called after the vertices from lo to hi (exclusive) have changed, or
        been added at the end, to upload them.
        '''
        self.vert_vbo._mark_dirty(lo, hi)

    def _normalize(self, X, Y):
        '''
        Converts float64 data coordinates to the float64 renormalized
        coordinates that the VBO holds as float32, using the base transform.
        '''
        m = self.plot.rmatrix
        if self.base is not None:
            m = m @ self.base

        # Only add the cross terms of a rotation or shear when there are
        # some, so that a NaN in Y doesn't turn X into NaN too, or vice versa.
        V_X  = X * m[0][0]
        V_X += m[0][3]
        V_Y  = Y * m[1][1]
        V_Y += m[1][3]
        if m[0][1]:
            V_X += Y * m[0][1]
        if m[1][0]:
            V_Y += X * m[1][0]
        return V_X, V_Y

    def set_transform(self, T):
        '''
        Sets the affine transform that maps the series' data coordinates to
        the plot's coordinates, as a 3x3 or 4x4 matrix such as the ones made
        by glotlib2.matrix (pass dtype=np.float64), or None for no transform.
        Only its 2D part is used: z is left alone.  It must be invertible.

        This is cheap: usually only the matrix the series is drawn with
        changes, and the data is renormalized only when the transform has
        moved far enough for float32 to lose precision.  For example, to tare
        a series so its leftmost visible point is drawn at y = 0, set
        matrix.translate(0, -y0, dtype=np.float64) from
        GLContextDelegate.handle_plot_view_moved().  Call it from the GUI
        thread; the plot uses it from the next frame on.
        '''
        A = None if T is None else _affine_4x4(T)
        self.transform = A
        if (A is None and self.base is None) or (
                A is not None and self.base is not None and
                np.array_equal(A, self.base)):
            self.dmatrix  = None
            self.dmatrixi = None
        else:
            R  = self.plot.rmatrix
            Ri = self.plot.rmatrixi
            if A is None:
                A_m, A_i = np.identity(4), np.identity(4)
            else:
                A_m, A_i = A, np.linalg.inv(A)
            if self.base is None:
                B_m, B_i = np.identity(4), np.identity(4)
            else:
                B_m, B_i = self.base, np.linalg.inv(self.base)
            self.dmatrix  = R @ A_m @ B_i @ Ri
            self.dmatrixi = R @ B_m @ A_i @ Ri
            self._check_precision()
        self.plot.ctx.mark_dirty()

    def _check_precision(self):
        '''
        Renormalizes the data to the current transform if drawing it from its
        base would lose float32 precision in the plot's current view.
        '''
        if self.dmatrix is None or self.plot.mvp is None:
            return
        if not self.plot._has_area():
            return

        m  = self.plot.mvp @ self.dmatrix
        mi = self.dmatrixi @ self.plot.mvpi
        if self.plot._loses_precision(m, mi):
            self.renormalize()

    def transformed_vertices(self):
        '''
        Returns the series' vertices in plot coordinates, with the transform
        applied, as float64.
        '''
        if self.transform is None:
            return self.vertices

        A = self.transform
        return self.vertices @ A[:2, :2].T + A[:2, 3]

    def _bounds(self):
        '''
        Returns the (l, r, b, t) rectangle that holds the series as drawn,
        with its transform applied, or None if it has no point to draw: it
        is empty, or every point has a NaN, None or infinite coordinate.
        '''
        vertices = self.transformed_vertices()
        finite   = np.isfinite(vertices)
        if not finite.all(axis=1).any():
            return None

        cleaned = np.where(finite, vertices, np.nan)
        l, b = np.nanmin(cleaned, axis=0)
        r, t = np.nanmax(cleaned, axis=0)
        return l, r, b, t

    def set_x_data(self, X):
        '''
        Replace the x coordinates of the original vertex data with the new X
        array and update the VBO data stored on the GPU with the normalized
        vertex data.
        '''
        X = np.asarray(X, dtype=np.float64)
        self.vertices[:, 0] = X
        self._vertices_changed(0, len(self.vertices))
        self._vbo_changed(0, len(self.vertices))

    def set_y_data(self, Y):
        '''
        Replace the y coordinates of the original vertex data with the new Y
        array and update the VBO data stored on the GPU with the normalized
        vertex data.
        '''
        Y = np.asarray(Y, dtype=np.float64)
        self.vertices[:, 1] = Y
        self._vertices_changed(0, len(self.vertices))
        self._vbo_changed(0, len(self.vertices))

    def set_x_y_data(self, X, Y):
        '''
        Replaces the vertices with X and Y, which may be longer or shorter.
        They stay in the array they are kept in if they fit, so that a
        series reloaded with fewer points to thin it, then appended to,
        needs no new memory.  X and Y may be views of the vertices.
        '''
        X = np.asarray(X, dtype=np.float64)
        Y = np.asarray(Y, dtype=np.float64)
        if len(X) != len(Y):
            raise ValueError('X and Y must have the same length')
        if len(X) > len(self._vbuf):
            self._vbuf = np.empty((len(X), 2))
        self._vertices       = self._vbuf[:len(X)]
        self._vertices[:, 0] = X
        self._vertices[:, 1] = Y
        self._vertices_changed(0, len(self.vertices))
        self.vert_vbo.resize(len(self.vertices))
        self._vbo_changed(0, len(self.vertices))

    def _vertices_changed(self, start, stop):
        '''
        Called after the vertices from start to stop (exclusive) have changed,
        or been added at the end.
        '''

    def npoints(self):
        '''
        Returns the number of data points in the series.
        '''
        return len(self.vertices)

    def sub_x_y_data(self, index, X, Y):
        '''
        Replaces the vertices from index on with X and Y, extending the
        series if they go past the end.  The index must be from 0 to
        len(vertices); ValueError is raised otherwise.
        '''
        _check_index(index, len(self.vertices))
        if len(X) == 0:
            return

        X   = np.asarray(X, dtype=np.float64)
        Y   = np.asarray(Y, dtype=np.float64)
        if len(X) != len(Y):
            raise ValueError('X and Y must have the same length')
        end = index + len(X)
        if end > len(self.vertices):
            self._resize(end)
        self._vertices[index:end, 0] = X
        self._vertices[index:end, 1] = Y
        self._vertices_changed(index, end)
        self.vert_vbo.resize(len(self.vertices))
        self._vbo_changed(index, end)

    def append_x_y_data(self, X, Y):
        self.sub_x_y_data(self.npoints(), X, Y)

    def _line_vertices(self):
        '''
        Returns (vao, line_vbo, first, n): draw lines through the n vertices
        of line_vbo from index first, with vao, a VAO made for line_vbo by
        _make_line_vao().
        '''
        return self.line_vao, self.vert_vbo, 0, len(self.vert_vbo)

    def _point_vertices(self):
        '''
        Returns (first, n): draw points at the n vertices of vert_vbo from
        index first.
        '''
        return 0, len(self.vert_vbo)

    def _bind_line_vao(self, vao, line_vbo, first):
        '''
        Binds vao, a VAO made for line_vbo by _make_line_vao(), so that it
        draws lines from vertex first on.  OpenGL 4.1 has no base instance
        for instanced draws, so this moves the start of the per-instance
        vertex attributes instead.
        '''
        GL.glBindVertexArray(vao)
        if self.line_vao_first[vao] == first:
            return

        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, line_vbo.vbo)
        line_vbo._attrib_pointer(0, 8 * first)
        line_vbo._attrib_pointer(1, 8 * first + 8)
        self.line_vao_first[vao] = first

    def draw(self, z, mvp32, resolution):
        if not self.visible:
            return
        if self.dmatrix is not None:
            mvp32 = np.array(self.plot.draw_mvp @ self.dmatrix,
                             dtype=np.float32)

        # Segment ends overlap at each joint, and the points are drawn over
        # them, so a translucent series would blend those pixels two or three
        # times and show darker patches.  Use the stencil buffer to draw each
        # pixel at most once per series.  Opaque series look the same either
        # way, so they skip it.
        GL.glEnable(GL.GL_BLEND)
        translucent = self.color[3] < 1
        if translucent:
            GL.glEnable(GL.GL_STENCIL_TEST)
            stencil_id = self.plot.ctx._next_stencil_id()
            GL.glStencilFunc(GL.GL_NOTEQUAL, stencil_id, 0xFF)
            GL.glStencilOp(GL.GL_KEEP, GL.GL_KEEP, GL.GL_REPLACE)

        if self.width:
            vao, line_vbo, first, n = self._line_vertices()
            if n >= 2:
                self._bind_line_vao(vao, line_vbo, first)
                self.plot.ctx.programs.square_line.use(
                    self.width, z, mvp32, color=self.color,
                    resolution=resolution)
                GL.glDrawArraysInstanced(GL.GL_TRIANGLES, 0,
                                         len(INSTANCE_GEOMETRY), n - 1)

        if self.point_width:
            first, n = self._point_vertices()
            if n >= 1:
                GL.glBindVertexArray(self.point_vao)
                self.plot.ctx.programs.frag_points.use(z, mvp32,
                                                       color=self.color)
                GL.glPointSize(self.point_width * self.plot.ctx.r_w)
                GL.glDrawArrays(GL.GL_POINTS, first, n)

        if translucent:
            GL.glDisable(GL.GL_STENCIL_TEST)
        GL.glDisable(GL.GL_BLEND)
