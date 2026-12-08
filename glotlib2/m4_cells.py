'''
The M4 reduction of a sorted-X series, kept in cells on a grid fixed in
data X.  Nothing here uses OpenGL.
'''
import numpy as np


# Column edges closer than this, in pixels, are merged: only those that
# float rounding split, for lines a whole number of pixels wide.
MERGE_OFFSETS = 1e-6

# Up to this many cells, holding up to this many vertices in all, are
# reduced from the vertices themselves rather than through the min/max
# pyramid, whose queries cost about 0.1 ms however small.
SMALL_CELLS    = 4
SMALL_VERTICES = 1 << 16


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


def _min_max_small(Y, starts, stops):
    '''
    Returns arrays (mini, maxi) of the indices of the smallest and largest
    finite Y between each of starts and stops (exclusive), from Y itself,
    as MinMaxPyramid.query() does: where there is none, both are the start.
    '''
    mini = np.empty(len(starts), dtype=np.int64)
    maxi = np.empty(len(starts), dtype=np.int64)
    for j, (s, e) in enumerate(zip(starts, stops)):
        V   = Y[s:e]
        nan = np.isnan(V)
        mini[j] = s + np.where(nan, np.inf, V).argmin()
        maxi[j] = s + np.where(nan, -np.inf, V).argmax()
    return mini, maxi


def edge_offsets(wpx):
    '''
    Returns the offsets in each pixel, from 0 up to 1, sorted, at which
    lines wpx pixels wide are split into columns for the reduction.

    A line covers the pixels whose centres are within wpx / 2 of it, so a
    vertex covers the same pixels wherever it is in a column that has no
    pixel centre +/- wpx / 2 in it.  Splitting there makes the reduction
    draw the same pixels as the whole data: at pixel edges for lines an
    odd number of pixels wide, at pixel centres for even widths, and at
    both offsets for other widths.  The offsets are symmetric about the
    pixel's centre, so they are the same counted from either side.
    '''
    offsets = sorted(((0.5 + wpx / 2) % 1, (0.5 - wpx / 2) % 1))
    gap     = offsets[1] - offsets[0]
    if min(gap, 1 - gap) < MERGE_OFFSETS:
        offsets = offsets[:1]
    return tuple(offsets)


class CellGrid:
    '''
    The cells that a series' data X is split into for the reduction: cell
    c runs from edge c up to edge c + 1, where edge c is at

        x0 + (c // n + offsets[c % n]) * h

    for the n offsets in each pixel, h being a pixel's width in data X.
    One formula serves every cell, so an edge comes out the same however
    it is reached.  Grids that compare equal have the same cells.
    '''
    def __init__(self, x0, h, offsets):
        self.x0      = x0
        self.h       = h
        self.offsets = offsets
        self.key     = (x0, h, offsets)
        self._off    = np.array(offsets)

    @classmethod
    def for_plot(cls, anchor, dx, a00, a03, wpx):
        '''
        Returns the grid for lines wpx pixels wide, drawn in a plot whose
        pixel edges are at anchor plus whole multiples of dx in plot X,
        through the transform plot X = a00 * X + a03.  Pixel p of the plot
        is then p (or -1 - p if a00 < 0) in the grid, which counts pixels
        in the direction of increasing data X.
        '''
        return cls((anchor - a03) / a00, dx / abs(a00), edge_offsets(wpx))

    def __eq__(self, other):
        return isinstance(other, CellGrid) and self.key == other.key

    def __hash__(self):
        return hash(self.key)

    def edges(self, C):
        '''
        Returns the data X of the edges C, an int64 array.
        '''
        n = len(self.offsets)
        return self.x0 + (C // n + self._off[C % n]) * self.h

    def cell_range(self, v_lo, v_hi):
        '''
        Returns (c_lo, c_hi): the cells from c_lo up to c_hi are the fewest
        that cover the grid's pixels from v_lo to v_hi, two integers.
        '''
        n    = len(self.offsets)
        c_lo = n * v_lo - (0 if self.offsets[0] == 0 else 1)
        return c_lo, n * v_hi


class M4Cells:
    '''
    The M4 reduction of a series in a range of cells of a CellGrid: for
    each cell, the first, last, smallest and largest vertex in it.  The
    cells are kept from one update() to the next, so that only those that
    come into the range, or that hold vertices that changed, are reduced
    again.
    '''
    def __init__(self):
        self.grid   = None
        self.c_lo   = 0
        self.c_hi   = 0
        self.N      = 0
        self.edges  = np.zeros(1)
        self.bounds = np.zeros(1, dtype=np.int64)
        self.m4     = np.zeros((0, 4), dtype=np.int64)

    def clear(self):
        '''
        Forgets the cells, so that the next update() reduces them all.
        '''
        self.grid = None

    def update(self, X, Y, pyramid, grid, c_lo, c_hi, dirty):
        '''
        Reduces the vertices with X and Y, a sorted-X series' whole vertex
        arrays, in cells c_lo up to c_hi of grid, and returns the indices
        of the vertices to draw lines through, in order: the vertices of
        each cell's reduction, plus the vertices just before and after the
        cells, if any, so that lines reach out of them.  pyramid is the
        series' MinMaxPyramid.  dirty is None, or the (lo, hi) range of
        vertices that may have changed, or been added at the end, since the
        last update.
        '''
        N = len(X)
        if (grid != self.grid or c_hi <= self.c_lo or c_lo >= self.c_hi or
                (dirty is None and N != self.N)):
            self.grid   = grid
            self.c_lo   = c_lo
            self.c_hi   = c_hi
            self.edges  = grid.edges(np.arange(c_lo, c_hi + 1,
                                               dtype=np.int64))
            self.bounds = _bisect_left(X, self.edges, 0, N)
            self.m4     = self._reduce(Y, pyramid, self.bounds[:-1],
                                       self.bounds[1:])
        else:
            if dirty is not None:
                self._apply_changes(X, Y, pyramid, *dirty)
            if (c_lo, c_hi) != (self.c_lo, self.c_hi):
                self._move(X, Y, pyramid, c_lo, c_hi)
        self.N = N
        return self.indices(N)

    def _apply_changes(self, X, Y, pyramid, lo, hi):
        '''
        Reduces again the cells that hold vertices lo up to hi, which have
        changed or been added at the end, or that they moved in or out of.
        '''
        # X stays sorted, so the vertices that changed can only have moved
        # between the vertices on either side of them, and only the edges
        # there can have moved between vertices.
        N  = len(X)
        xa = X[lo - 1] if lo > 0 else -np.inf
        xb = X[hi] if hi < N else np.inf
        E  = self.edges
        B  = self.bounds
        e0 = np.searchsorted(E, xa, side='right')
        e1 = np.searchsorted(E, xb, side='right')
        if e0 < e1:
            B[e0:e1] = _bisect_left(X, E[e0:e1], lo, hi)

        # The cells next to those edges, and those holding the vertices.
        ncells = len(self.m4)
        r0 = [max(e0 - 1, 0)] if e0 < e1 else []
        r1 = [min(e1, ncells)] if e0 < e1 else []
        i0 = np.searchsorted(B[1:], lo, side='right')
        i1 = np.searchsorted(B[:-1], hi, side='left')
        if i0 < i1:
            r0.append(i0)
            r1.append(i1)
        if r0:
            r0 = min(r0)
            r1 = max(r1)
            self.m4[r0:r1] = self._reduce(Y, pyramid, B[r0:r1],
                                          B[r0 + 1:r1 + 1])

    def _move(self, X, Y, pyramid, c_lo, c_hi):
        '''
        Moves the range of cells to c_lo up to c_hi, which overlaps the
        range held, dropping the cells that leave it and reducing those
        that come into it.
        '''
        N      = len(X)
        k0     = max(c_lo, self.c_lo) - self.c_lo
        k1     = min(c_hi, self.c_hi) - self.c_lo
        edges  = [self.edges[k0:k1 + 1]]
        bounds = [self.bounds[k0:k1 + 1]]
        m4     = [self.m4[k0:k1]]

        if c_lo < self.c_lo:
            E = self.grid.edges(np.arange(c_lo, self.c_lo, dtype=np.int64))
            B = _bisect_left(X, E, 0, bounds[0][0])
            edges.insert(0, E)
            bounds.insert(0, B)
            m4.insert(0, self._reduce(Y, pyramid, B,
                                      np.append(B[1:], bounds[1][0])))
        if c_hi > self.c_hi:
            E = self.grid.edges(np.arange(self.c_hi + 1, c_hi + 1,
                                          dtype=np.int64))
            B = _bisect_left(X, E, bounds[-1][-1], N)
            m4.append(self._reduce(Y, pyramid,
                                   np.insert(B[:-1], 0, bounds[-1][-1]), B))
            edges.append(E)
            bounds.append(B)

        self.c_lo   = c_lo
        self.c_hi   = c_hi
        self.edges  = np.concatenate(edges)
        self.bounds = np.concatenate(bounds)
        self.m4     = np.concatenate(m4)

    @staticmethod
    def _reduce(Y, pyramid, starts, stops):
        '''
        Returns the reduction of the cells holding the vertices from each
        of starts up to each of stops: an array of rows of the four vertex
        indices, sorted, or of -1 for an empty cell.
        '''
        m4   = np.full((len(starts), 4), -1, dtype=np.int64)
        full = stops > starts
        s    = starts[full]
        e    = stops[full]
        if len(s):
            if len(s) <= SMALL_CELLS and (e - s).sum() <= SMALL_VERTICES:
                mini, maxi = _min_max_small(Y, s, e)
            else:
                _, mini, _, maxi = pyramid.query(Y, s, e)
            rows = np.column_stack((s, mini, maxi, e - 1))
            rows.sort(axis=1)
            m4[full] = rows
        return m4

    def indices(self, N):
        '''
        Returns the indices of the vertices to draw, as update() does, for
        a series of N vertices.
        '''
        F    = self.m4.ravel()
        keep = F >= 0
        keep[1:] &= F[1:] != F[:-1]
        a, b   = self.bounds[0], self.bounds[-1]
        before = [a - 1] if a > 0 else []
        after  = [b] if b < N else []
        return np.concatenate((before, F[keep], after)).astype(np.int64)


def _first_difference(A, B):
    '''
    Returns the first index at which the equal-length arrays A and B differ,
    or their length.
    '''
    diff = np.flatnonzero(A != B)
    return diff[0] if len(diff) else len(A)


class Layout:
    '''
    Where the vertices to draw lines through, a sorted list of vertex
    indices, sit in a buffer of cap slots: from slot base on.  Each frame's
    list mostly repeats the last one, minus some at the start and with
    changes at the end, so place() keeps them in the slots they are in,
    leaving room at both ends, and says which to write.
    '''
    def __init__(self):
        self.I    = None
        self.base = 0
        self.cap  = 0

    def clear(self):
        '''
        Forgets what the slots hold, so that the next place() writes all.
        '''
        self.I = None

    def place(self, I, changed):
        '''
        Places the indices I, and returns the (lo, hi) ranges of them, as
        positions in I, whose vertices must be written to the slots from
        base + lo to base + hi.  changed is None or the (lo, hi) range of
        vertices that changed since the last place().  cap may grow, in
        which case every vertex is written.
        '''
        old    = self.I
        n      = len(I)
        pieces = None
        base   = self.base
        if old is not None and len(old) and n:
            if I[0] >= old[0]:
                # Some vertices left at the start.
                j = np.searchsorted(old, I[0])
                if (j < len(old) and old[j] == I[0] and
                        self.base + j + n <= self.cap):
                    m      = min(n, len(old) - j)
                    q      = _first_difference(old[j:j + m], I[:m])
                    pieces = [(q, n)]
                    base   = self.base + j
            else:
                # Some vertices came in at the start.
                i = np.searchsorted(I, old[0])
                if (i < n and I[i] == old[0] and i <= self.base and
                        self.base - i + n <= self.cap):
                    m      = min(n - i, len(old))
                    q      = i + _first_difference(old[:m], I[i:i + m])
                    pieces = [(0, i), (q, n)]
                    base   = self.base - i
        if pieces is None:
            # Start afresh in the middle, with as much room on either side.
            if self.cap < 2 * n:
                self.cap = 1 << max(2 * n - 1, 1).bit_length()
            base   = (self.cap - n) // 2
            pieces = [(0, n)]
        elif changed is not None:
            p0 = np.searchsorted(I, changed[0])
            p1 = np.searchsorted(I, changed[1])
            pieces.append((p0, p1))

        self.I    = I
        self.base = int(base)
        merged    = []
        for lo, hi in sorted(p for p in pieces if p[0] < p[1]):
            if merged and lo <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(hi, merged[-1][1]))
            else:
                merged.append((lo, hi))
        return merged
