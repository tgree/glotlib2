import numpy as np

from . import series


def _step_y(Y):
    '''
    Returns the vertex Y values for step points with the values Y: each
    point's, then the step to the next point's.  A NaN point marks a gap, so
    the step after it is NaN too and no line crosses the gap.
    '''
    Y        = np.asarray(Y, dtype=np.float64)
    vY       = np.empty(len(Y) * 2 - 1, dtype=np.float64)
    vY[0::2] = Y
    vY[1::2] = np.where(np.isnan(Y[:-1]), np.nan, Y[1:])
    return vY


class StepSeries(series.Series):
    def __init__(self, plot, vertices, **kwargs):
        vertices = self._expand_vertices_left(vertices)
        super().__init__(plot, vertices, **kwargs)

    @staticmethod
    def _expand_vertices_left(vertices):
        if len(vertices) == 0:
            return vertices

        vs          = np.empty((len(vertices) * 2 - 1, 2), dtype=vertices.dtype)
        vs[0::2]    = vertices
        vs[1::2, 0] = vertices[0:len(vertices) - 1, 0]
        vs[:, 1]    = _step_y(vertices[:, 1])
        return vs

    def _nvertices(self, npoints):
        return max(2 * npoints - 1, 0)

    def npoints(self):
        '''
        Returns the number of data points in the series.  Each point after
        the first adds two vertices: the step up or down to it, then the
        point itself.
        '''
        return (len(self.vertices) + 1) // 2

    def set_x_data(self, X):
        vX       = np.empty(len(X) * 2 - 1, dtype=np.float64)
        vX[0::2] = X
        vX[1::2] = X[0:len(X) - 1]
        super().set_x_data(vX)

    def set_y_data(self, Y):
        super().set_y_data(_step_y(Y))

    def set_x_y_data(self, X, Y):
        if len(X) == 0:
            super().set_x_y_data(X, Y)
            return

        vX       = np.empty(len(X) * 2 - 1, dtype=np.float64)
        vX[0::2] = X
        vX[1::2] = X[0:len(X) - 1]

        super().set_x_y_data(vX, _step_y(Y))

    def sub_x_y_data(self, index, X, Y):
        '''
        Substitutes data points starting at the point index, extending the
        series if they go past the end.  Unlike Series.sub_x_y_data(), index
        counts data points, not vertices: from 0 to npoints().
        '''
        series._check_index(index, self.npoints())
        if len(X) == 0:
            return

        # Vertices 0, 2, 4, 6 are at X[0], X[1], X[2], X[3], ...
        # Vertices 1, 3, 5, 7 are at X[0], X[1], X[2], ...
        vX       = np.empty(len(X) * 2 - 1, dtype=np.float64)
        vX[0::2] = X
        vX[1::2] = X[0:len(X) - 1]

        # Vertices 0, 2, 4, 6 are at Y[0], Y[1], Y[2], Y[3], ...
        # Vertices 1, 3, 5, 7 are at Y[1], Y[2], Y[3], ..., or NaN after a
        # NaN point.
        Y  = np.asarray(Y, dtype=np.float64)
        vY = _step_y(Y)

        # The new points also change the steps on either side of them: the
        # step from the previous point up or down to Y[0], and the step from
        # the last new point to the next old one:
        #
        #   *               *---*
        #   |         or    |
        #   *---*           *
        #
        # Either is NaN if the point it leaves is.
        start = 2 * index
        end   = index + len(X)
        if index > 0:
            prev  = self.vertices[start - 2]
            vX    = np.concatenate(([prev[0]], vX))
            vY    = np.concatenate(([np.nan if np.isnan(prev[1]) else Y[0]],
                                    vY))
            start = start - 1
        if end < self.npoints():
            vX = np.append(vX, X[-1])
            vY = np.append(vY, (np.nan if np.isnan(Y[-1])
                                else self.vertices[2 * end][1]))

        super().sub_x_y_data(start, vX, vY)
