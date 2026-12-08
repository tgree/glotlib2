import bisect
import math

import numpy as np
from OpenGL import GL

from . import vbo
from .series import Series, _check_index
from .step_series import StepSeries


# The min/max pyramid stores levels with blocks of 2**FIRST_LEVEL vertices
# and up; queries compute the finer levels from the vertices themselves.
FIRST_LEVEL = 3

# Blocks per chunk when building the first stored level from the vertices,
# to bound the temporary memory used.
BUILD_CHUNK = 1 << 17

# Level of detail is used when more than this many vertices per pixel column
# would be drawn.
LOD_THRESHOLD = 8

# Column edges closer than this, in pixels, are merged.  Plots draw lines a
# little narrower than asked, since their viewport is inset by a point, which
# would otherwise split the columns for an even width in two.
MERGE_OFFSETS = 0.01


def _check_x(X):
    '''
    Raises ValueError unless the X array is non-decreasing and finite.  A NaN
    fails the comparison with its neighbours, and in a sorted array only the
    ends can be infinite.
    '''
    if len(X) == 0:
        return
    if not (np.isfinite(X[0]) and np.isfinite(X[-1]) and
            np.all(X[1:] >= X[:-1])):
        raise ValueError('X must be finite and non-decreasing')


def _bisect_left(X, targets, lo, hi):
    '''
    Vectorized bisect.bisect_left(X, t, lo, hi) for each t in the sorted
    array targets.  X may be a strided view, which np.searchsorted() would
    copy whole, so this only reads a sample of it and then searches between
    the samples.
    '''
    n    = hi - lo
    step = max(1, n // (4 * len(targets) + 1))
    j    = np.searchsorted(X[lo:hi:step], targets)
    L    = np.where(j > 0, lo + (j - 1) * step + 1, lo)
    H    = np.minimum(lo + j * step, hi)
    while True:
        active = L < H
        if not active.any():
            return L
        M  = (L + H) >> 1
        go = X[np.where(active, M, lo)] < targets
        L  = np.where(active & go, M + 1, L)
        H  = np.where(active & ~go, M, H)


class _Level:
    '''
    One level of a MinMaxPyramid: for each full block of 2**k vertices, the
    smallest and largest finite Y in it and their vertex indices.  A block
    with no finite Y has a min of +inf and a max of -inf.  The arrays have
    spare capacity at the end so that appends are cheap; only the first n
    entries are valid.  They hold at least the number of blocks reserved.
    '''
    def __init__(self, reserved=0):
        self.n        = 0
        self.reserved = 0
        self.minv     = np.empty(0)
        self.maxv     = np.empty(0)
        self.mini     = np.empty(0, dtype=np.int64)
        self.maxi     = np.empty(0, dtype=np.int64)
        self.reserve(reserved)

    def reserve(self, n):
        self.reserved = n
        if n > len(self.minv):
            self._realloc(n)

    def resize(self, n):
        cap  = len(self.minv)
        want = self.reserved if n <= self.reserved else vbo.ceil_pow2(n)
        if n > cap or (n < cap // 4 and want < cap):
            self._realloc(want)
        self.n = n

    def _realloc(self, cap):
        keep = min(cap, self.n)
        for name in ('minv', 'maxv', 'mini', 'maxi'):
            old = getattr(self, name)
            new = np.empty(cap, dtype=old.dtype)
            new[:keep] = old[:keep]
            setattr(self, name, new)


class MinMaxPyramid:
    '''
    Like a mipmap for a polyline's Y values: level k holds the min and max Y
    of every block of 2**k vertices, and the indices of the vertices that
    hold them, so that the min and max over any range of vertices can be
    found in O(log N).  The stored levels start at FIRST_LEVEL, so they add
    up to about half a vertex array's worth of memory.  NaN Y values are
    left out of the mins and maxes.

    Only full blocks are stored.  Indices are vertex indices, so a ring
    buffer could later drop whole blocks of the coarsest level used from the
    front, offsetting the indices, without rebuilding the rest.
    '''
    def __init__(self):
        self.levels   = []
        self.reserved = 0

    def reserve(self, nvertices):
        '''
        Makes the levels hold at least the blocks of nvertices vertices.
        '''
        self.reserved = nvertices
        for i, level in enumerate(self.levels):
            level.reserve(nvertices >> (FIRST_LEVEL + i))

    def update(self, Y, start, stop):
        '''
        Updates the blocks that hold the vertices from start to stop
        (exclusive), whose Y values are in Y, the series' whole Y array.
        If the length of Y changed, stop must be len(Y).
        '''
        N = len(Y)
        k = FIRST_LEVEL
        i = 0
        while N >> k:
            if i == len(self.levels):
                self.levels.append(_Level(self.reserved >> k))
            level = self.levels[i]
            n     = N >> k
            j0    = min(start >> k, level.n)
            j1    = n if n != level.n else min(n, -(-stop >> k))
            level.resize(n)
            if j0 < j1:
                if i == 0:
                    self._build_first(level, Y, j0, j1)
                else:
                    self._build_next(level, self.levels[i - 1], j0, j1)
            k += 1
            i += 1
        del self.levels[i:]

    @staticmethod
    def _build_first(level, Y, j0, j1):
        B = 1 << FIRST_LEVEL
        for c0 in range(j0, j1, BUILD_CHUNK):
            c1   = min(c0 + BUILD_CHUNK, j1)
            V    = Y[c0 * B:c1 * B].reshape(c1 - c0, B)
            nan  = np.isnan(V)
            base = np.arange(c0, c1) * B
            rows = np.arange(c1 - c0)

            W = np.where(nan, np.inf, V)
            a = W.argmin(axis=1)
            level.minv[c0:c1] = W[rows, a]
            level.mini[c0:c1] = base + a

            W = np.where(nan, -np.inf, V)
            a = W.argmax(axis=1)
            level.maxv[c0:c1] = W[rows, a]
            level.maxi[c0:c1] = base + a

    @staticmethod
    def _build_next(level, prev, j0, j1):
        s = slice(2 * j0, 2 * j1)
        V = prev.minv[s].reshape(-1, 2)
        I = prev.mini[s].reshape(-1, 2)
        right = V[:, 1] < V[:, 0]
        level.minv[j0:j1] = np.where(right, V[:, 1], V[:, 0])
        level.mini[j0:j1] = np.where(right, I[:, 1], I[:, 0])

        V = prev.maxv[s].reshape(-1, 2)
        I = prev.maxi[s].reshape(-1, 2)
        right = V[:, 1] > V[:, 0]
        level.maxv[j0:j1] = np.where(right, V[:, 1], V[:, 0])
        level.maxi[j0:j1] = np.where(right, I[:, 1], I[:, 0])

    @staticmethod
    def _partials(Y, lo, hi):
        '''
        Returns (minv, mini, maxv, maxi) over the vertices from lo to hi
        (exclusive) that are not in a whole block of the first stored level:
        those before the first block boundary at or after lo and those after
        the last one at or before hi.  Each part has fewer than a block's
        vertices, so they are gathered from Y in one go.
        '''
        B     = 1 << FIRST_LEVEL
        head0 = lo
        head1 = np.minimum(hi, -(-lo // B) * B)
        tail0 = np.maximum(head1, (hi // B) * B)
        tail1 = hi

        # Row j holds the j-th vertex of each part; rows past a part's end
        # are masked off.
        j     = np.arange(B)[:, None]
        I     = np.concatenate((head0, tail0)) + j
        valid = I < np.concatenate((head1, tail1))
        I     = np.minimum(I, len(Y) - 1)
        V     = Y[I]
        valid &= ~np.isnan(V)
        Vmin  = np.where(valid, V, np.inf)
        Vmax  = np.where(valid, V, -np.inf)

        minv, mini = Vmin[0].copy(), I[0].copy()
        maxv, maxi = Vmax[0].copy(), I[0].copy()
        for r in range(1, B):
            take = Vmin[r] < minv
            np.copyto(minv, Vmin[r], where=take)
            np.copyto(mini, I[r], where=take)
            take = Vmax[r] > maxv
            np.copyto(maxv, Vmax[r], where=take)
            np.copyto(maxi, I[r], where=take)

        n = len(lo)
        take = minv[n:] < minv[:n]
        minv = np.where(take, minv[n:], minv[:n])
        mini = np.where(take, mini[n:], mini[:n])
        take = maxv[n:] > maxv[:n]
        maxv = np.where(take, maxv[n:], maxv[:n])
        maxi = np.where(take, maxi[n:], maxi[:n])
        return minv, mini, maxv, maxi

    def _merge(self, k, J, m, minv, mini, maxv, maxi):
        '''
        Merges the min and max of the blocks J of stored level k into minv,
        mini, maxv and maxi where m is True.  Elsewhere J may be out of
        range.
        '''
        level = self.levels[k - FIRST_LEVEL]
        J     = np.minimum(J, level.n - 1)
        bminv = level.minv[J]
        take  = m & (bminv < minv)
        np.copyto(minv, bminv, where=take)
        np.copyto(mini, level.mini[J], where=take)
        bmaxv = level.maxv[J]
        take  = m & (bmaxv > maxv)
        np.copyto(maxv, bmaxv, where=take)
        np.copyto(maxi, level.maxi[J], where=take)

    def query(self, Y, starts, stops):
        '''
        Returns arrays (minv, mini, maxv, maxi): the min and max finite Y
        between each pair of vertex indices in starts and stops (exclusive),
        and the indices of the vertices that hold them.  Where a range has no
        finite Y, minv is +inf, maxv is -inf and both indices are its start.
        '''
        lo = np.array(starts, dtype=np.int64)
        hi = np.array(stops, dtype=np.int64)
        minv, mini, maxv, maxi = self._partials(Y, lo, hi)

        # The whole blocks of the first stored level left in each range.
        # Walk up the levels as in a bottom-up segment tree query: at each
        # level, an odd block at either end of a range is used whole, and
        # the rest of the range is left to the next level.
        B  = 1 << FIRST_LEVEL
        lo = -(-lo // B)
        hi = np.maximum(hi // B, lo)
        k  = FIRST_LEVEL
        while True:
            active = lo < hi
            if not active.any():
                return minv, mini, maxv, maxi

            left  = active & ((lo & 1) == 1)
            right = active & ((hi & 1) == 1)
            hi   -= right
            if left.any():
                self._merge(k, lo, left, minv, mini, maxv, maxi)
            if right.any():
                self._merge(k, hi, right, minv, mini, maxv, maxi)
            lo += left
            lo >>= 1
            hi >>= 1
            k   += 1


class SortedXMixin:
    '''
    Mixin for a series whose X values never decrease and are never NaN, None
    or infinite.  The data setters check this, raising ValueError and leaving
    the data unchanged if new data would break it.

    Knowing that X is sorted lets the series draw only the part of its data
    that is in view.  When many vertices fall in each pixel column, lines
    and steps are drawn through a reduction of the data instead: the first,
    last, smallest and largest point in each pixel column (the M4 reduction
    of Jugel et al., 2014), which looks the same when drawn.  A min/max
    pyramid over the data makes that reduction cheap at any zoom.  Points
    can't be reduced without losing some, so they are only culled.  Lines
    are only reduced while the series' transform keeps X and Y apart.

    lod_threshold is the number of vertices per pixel column above which
    lines are reduced; math.inf turns the reduction off.

    index_range() and y_range() find the points in a range of X, and the
    range of their Y, in O(log N) time, for snapping and the like.
    '''
    STRIDE = 1

    def __init__(self, plot, vertices, **kwargs):
        _check_x(vertices[:, 0])
        self.pyramid        = MinMaxPyramid()
        self.lod_threshold  = LOD_THRESHOLD
        self.lod_vbo        = vbo.VBO(plot.ctx, np.empty((0, 2)))
        self.lod_line_vao   = None
        self.lod_key        = None
        self.data_version   = 0
        self.norm_version   = 0
        self.vbo_valid      = (0, 0)
        self.lines_to_draw  = None
        self.points_to_draw = None
        super().__init__(plot, vertices, **kwargs)
        self.pyramid.update(self.vertices[:, 1], 0, len(self.vertices))

    def _init_gl(self):
        super()._init_gl()
        self.lod_vbo._init_gl()
        self.lod_line_vao = self._make_line_vao(self.lod_vbo)

    def _free_gl(self):
        GL.glDeleteVertexArrays(1, [self.lod_line_vao])
        self.line_vao_first.pop(self.lod_line_vao)
        self.lod_line_vao = None
        self.lod_vbo._free_gl()
        super()._free_gl()

    def _point_x(self):
        '''
        Returns the X values of the data points, as a view.
        '''
        return self.vertices[::self.STRIDE, 0]

    def set_x_data(self, X):
        X = np.asarray(X, dtype=np.float64)
        if len(X) != self.npoints():
            raise ValueError('X must have one value per point')
        _check_x(X)
        super().set_x_data(X)

    def sub_x_y_data(self, index, X, Y):
        _check_index(index, self.npoints())
        X = np.asarray(X, dtype=np.float64)
        if len(X):
            _check_x(X)
            PX  = self._point_x()
            end = index + len(X)
            if index > 0 and not X[0] >= PX[index - 1]:
                raise ValueError('X must not decrease from the point before')
            if end < len(PX) and not X[-1] <= PX[end]:
                raise ValueError('X must not decrease to the point after')
        super().sub_x_y_data(index, X, Y)

    def _vertices_changed(self, start, stop):
        self.pyramid.update(self.vertices[:, 1], start, stop)
        self.data_version += 1

    def set_x_y_data(self, X, Y):
        X = np.asarray(X, dtype=np.float64)
        _check_x(X)
        self.vbo_valid = (0, 0)
        super().set_x_y_data(X, Y)

    def _renormalize_vbo(self):
        # Long series are mostly drawn in part, or through the reduced data,
        # so only the vertices drawn from the VBO are normalized again, as
        # they are drawn.
        self.norm_version += 1
        self.vbo_valid      = (0, 0)

    def reserve(self, npoints):
        super().reserve(npoints)
        self.pyramid.reserve(self._nvertices(npoints))

    def _vbo_keep_range(self):
        return self.vbo_valid

    def _vbo_changed(self, lo, hi):
        # The VBO holds one range of vertices normalized.  Changes that
        # touch it are uploaded at the next paint and join it, so that
        # vertices appended in view are uploaded once, before drawing.  The
        # rest are normalized when they are drawn, if ever.
        vlo, vhi = self.vbo_valid
        if vlo < vhi and lo <= vhi and vlo <= hi:
            self.vbo_valid = (min(lo, vlo), max(hi, vhi))
            super()._vbo_changed(lo, hi)

    def _normalize_vbo_range(self, start, stop):
        '''
        Makes sure that the VBO holds the vertices from start to stop
        (exclusive) normalized for the current base, uploading those that
        aren't.  The vertices it holds normalized are always one range, so
        this may forget others.  The context must be active.
        '''
        lo, hi = self.vbo_valid
        if lo <= start and stop <= hi:
            return
        if stop < lo or start > hi:
            pieces = [(start, stop)]
            self.vbo_valid = (start, stop)
        else:
            pieces = [p for p in ((start, lo), (hi, stop)) if p[0] < p[1]]
            self.vbo_valid = (min(start, lo), max(stop, hi))

        for p0, p1 in pieces:
            self.vert_vbo._upload_now(p0, p1)

    def index_range(self, x0, x1):
        '''
        Returns (i0, i1) such that the data points from index i0 up to but
        not including i1 are those with x0 <= X <= x1, in data coordinates,
        before the series' transform.
        '''
        PX = self._point_x()
        return bisect.bisect_left(PX, x0), bisect.bisect_right(PX, x1)

    def y_range(self, x0, x1):
        '''
        Returns (min, max) of the finite Y values of the data points with
        x0 <= X <= x1, in data coordinates, before the series' transform, or
        None if there are none.  Takes O(log N) time.
        '''
        i0, i1 = self.index_range(x0, x1)
        if i0 >= i1:
            return None

        # Each step vertex repeats the X of the point before it and the Y
        # of the point after, so these vertices hold exactly these points' Y.
        v0 = i0 * self.STRIDE
        v1 = (i1 - 1) * self.STRIDE + 1
        minv, _, maxv, _ = self.pyramid.query(self.vertices[:, 1], [v0], [v1])
        if minv[0] > maxv[0]:
            return None
        return float(minv[0]), float(maxv[0])

    def _keeps_axes_apart(self):
        A = self.transform
        return A is None or (A[0][1] == 0 and A[1][0] == 0)

    def _bounds(self):
        if not self._keeps_axes_apart():
            return super()._bounds()

        N = len(self.vertices)
        Y = self.vertices[:, 1]
        minv, _, maxv, _ = self.pyramid.query(Y, [0], [N])
        if not minv[0] <= maxv[0]:
            return None

        # X is finite everywhere, but snapping only counts points with a
        # finite Y.  Look for the first and last ones from each end.
        X = self.vertices[:, 0]
        l = X[self._first_finite(Y)]
        r = X[N - 1 - self._first_finite(Y[::-1])]
        b = minv[0]
        t = maxv[0]
        A = self.transform
        if A is not None:
            l, r = sorted((A[0][0] * l + A[0][3], A[0][0] * r + A[0][3]))
            b, t = sorted((A[1][1] * b + A[1][3], A[1][1] * t + A[1][3]))
        return l, r, b, t

    @staticmethod
    def _first_finite(Y):
        '''
        Returns the index of the first finite value in Y, which must have
        one, looking at more of it each time.
        '''
        n = 1024
        while True:
            hits = np.flatnonzero(np.isfinite(Y[:n]))
            if len(hits):
                return hits[0]
            n *= 4

    def _view_x_range(self, margin=0):
        '''
        Returns the range of data X, before the series' transform, that the
        plot's view can show, widened by margin pixels on each side.  If the
        transform mixes X and Y, this is the X range of the parallelogram
        that maps to the view.
        '''
        l, r = self.plot.x_axis.min, self.plot.x_axis.max
        b, t = self.plot.y_axis.min, self.plot.y_axis.max
        mx   = margin * (r - l) / self.plot.fb_w
        my   = margin * (t - b) / self.plot.fb_h
        l   -= mx
        r   += mx
        A    = self.transform
        if A is None:
            return l, r
        if self._keeps_axes_apart():
            return tuple(sorted(((l - A[0][3]) / A[0][0],
                                 (r - A[0][3]) / A[0][0])))

        b      -= my
        t      += my
        corners = np.linalg.inv(A) @ ((l, r, l, r), (b, b, t, t),
                                      (0, 0, 0, 0), (1, 1, 1, 1))
        return corners[0].min(), corners[0].max()

    @staticmethod
    def _column_edges(xlo, xhi, flip, ncols, wpx, margin):
        '''
        Returns the data X of the edges between the columns that the view
        from xlo to xhi, ncols pixels wide, is split into for the reduction,
        extended margin pixels to either side; flip is True if the view shows
        xhi on the left.  Lines are wpx pixels wide.

        A line covers the pixels whose centres are within wpx / 2 of it, so
        a vertex covers the same pixels wherever it is in a column that has
        no pixel centre +/- wpx / 2 in it.  Splitting the view there makes
        the reduction draw the same pixels as the whole data: at pixel edges
        for lines an odd number of pixels wide, at pixel centres for even
        widths, and at both offsets for other widths.
        '''
        offsets = sorted(((0.5 + wpx / 2) % 1, (0.5 - wpx / 2) % 1))
        gap     = abs(offsets[0] - offsets[1])
        if min(gap, 1 - gap) < MERGE_OFFSETS:
            offsets = offsets[:1]
        p = np.arange(-margin - 1, ncols + margin + 1)
        u = (p[:, None] + offsets).ravel()
        u = u[(u > -margin) & (u < ncols + margin)]
        if flip:
            u = ncols - u[::-1]
        return xlo + (xhi - xlo) * (u / ncols)

    def _lod_vertices(self, a, b, edges):
        '''
        Returns the indices of the vertices to draw lines through, where
        vertices a up to b are those in view, give or take a margin, and
        edges holds the X of the edges between the columns the view is split
        into: the first, last, smallest and largest in each column, in order,
        plus the vertices just before a and at b, if any, so that lines reach
        out of the view.
        '''
        X = self.vertices[:, 0]
        N = len(X)

        # Split the vertices in view into the columns, dropping empty ones.
        bounds       = np.empty(len(edges) + 2, dtype=np.int64)
        bounds[0]    = a
        bounds[-1]   = b
        bounds[1:-1] = _bisect_left(X, edges, a, b)
        starts = bounds[:-1]
        stops  = bounds[1:]
        keep   = stops > starts
        starts = starts[keep]
        stops  = stops[keep]

        _, mini, _, maxi = self.pyramid.query(self.vertices[:, 1], starts,
                                              stops)
        I = np.column_stack((starts, mini, maxi, stops - 1))
        I.sort(axis=1)
        I = I.ravel()
        if len(I):
            I = I[np.concatenate(([True], I[1:] != I[:-1]))]

        before = [a - 1] if a > 0 else []
        after  = [b] if b < N else []
        return np.concatenate((before, I, after)).astype(np.int64)

    def _update_view(self):
        '''
        Works out which vertices to draw for the plot's current view, and
        uploads the reduced data if lines are to be drawn through it.
        '''
        # Lines and points just outside the view still cover pixels at its
        # edges, so take in the vertices up to a margin as wide as half the
        # line or point, and a pixel more.
        ncols  = self.plot.fb_w
        wpx    = (self.width or 0) * self.plot.ctx.r_w
        ppx    = (self.point_width or 0) * self.plot.ctx.r_w
        margin = math.ceil(max(wpx, ppx) / 2) + 1

        N  = len(self.vertices)
        X  = self.vertices[:, 0]
        lo, hi = self._view_x_range(margin)
        a  = bisect.bisect_left(X, lo)
        b  = bisect.bisect_right(X, hi)

        # Draw one more vertex on either side, so that lines reach the edges.
        first = max(a - 1, 0)
        n     = min(b + 1, N) - first
        self.points_to_draw = (first, n)
        self.lines_to_draw  = (self.line_vao, self.vert_vbo, first, n)

        if (not self.width or not self._keeps_axes_apart() or
                b - a <= self.lod_threshold * ncols):
            self._normalize_vbo_range(first, first + n)
            return
        if self.point_width:
            self._normalize_vbo_range(first, first + n)

        xlo, xhi = self._view_x_range()
        flip = self.transform is not None and self.transform[0][0] < 0
        key  = (a, b, xlo, xhi, flip, ncols, wpx, margin, self.data_version,
                self.norm_version)
        if key != self.lod_key:
            edges = self._column_edges(xlo, xhi, flip, ncols, wpx, margin)
            I = self._lod_vertices(a, b, edges)
            V = self.vertices[I]
            self.lod_vbo._set_x_y_data_now(*self._normalize(V[:, 0],
                                                            V[:, 1]))
            self.lod_key = key
        self.lines_to_draw = (self.lod_line_vao, self.lod_vbo, 0,
                              len(self.lod_vbo))

    def _line_vertices(self):
        return self.lines_to_draw

    def _point_vertices(self):
        return self.points_to_draw

    def draw(self, z, mvp32, resolution):
        if self.visible:
            self._update_view()
        super().draw(z, mvp32, resolution)


class SortedXSeries(SortedXMixin, Series):
    '''
    A Series whose X values never decrease; see SortedXMixin.
    '''


class SortedXStepSeries(SortedXMixin, StepSeries):
    '''
    A StepSeries whose X values never decrease; see SortedXMixin.  Its
    vertices never decrease in X either: each step vertex repeats the X of
    the point before it.
    '''
    STRIDE = 2
