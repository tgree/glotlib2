import argparse
import math
import time

import glfw
import numpy as np
from OpenGL import GL

import glotlib2.glfw
import glotlib2
from glotlib2.sorted_x_series import LOD_THRESHOLD


# The glfw version of tests/pyside6/test24.py, without its benchmark and
# comparison modes.
#
# Long time series: by default five noisy sensors read at 4 Hz for 30 days,
# about 10 million points each, in one plot.  The second series has three
# gaps, from hours to days long, each starting with a NaN reading as a
# recording does when a sensor disconnects.  The window title shows how long
# each frame took to draw, measured with glFinish() before and after.  Pan,
# zoom and snap (space bar) as usual; 'v' snaps vertically to the data in
# view and 'l' turns level of detail off and on, to compare.
DAY = 86400


# Where the second series' gaps start and how long they last, as fractions
# of the time span: over 30 days, two days from day 5, 6.5 hours from day
# 15.3 and 3.6 hours from day 22.4.
GAPS = ((1 / 6, 1 / 15), (0.511, 0.009), (0.7467, 0.005))


def add_gaps(X, Y, gaps):
    '''
    Returns X and Y with no readings in each of the gaps, given as (start,
    length) fractions of X's span, and a NaN reading at the start of each,
    as a recording does when a sensor disconnects.
    '''
    span = X[-1] - X[0]
    for start, length in gaps:
        g0 = X[0] + span * start
        i0 = np.searchsorted(X, g0)
        i1 = np.searchsorted(X, g0 + span * length)
        X  = np.concatenate((X[:i0], [g0], X[i1:]))
        Y  = np.concatenate((Y[:i0], [np.nan], Y[i1:]))
    return X, Y


def make_data(nseries, days, rate, seed=24):
    '''
    Returns a list of (X, Y) arrays: X in seconds, sampled at about rate Hz
    with a little jitter, and Y a pressure-like reading with a daily cycle,
    a slow drift and noise.  The second series has gaps in it, each marked
    by a NaN reading.
    '''
    rng = np.random.default_rng(seed)
    N   = int(days * DAY * rate)
    X   = np.arange(N, dtype=np.float64) / rate
    X  += rng.uniform(0, 0.1 / rate, size=N)
    data = []
    for i in range(nseries):
        Y  = np.sin(2 * np.pi * X / DAY + i) * 0.05
        Y += np.cumsum(rng.normal(scale=2e-5, size=N))
        Y += rng.normal(scale=0.01, size=N)
        Y += 14.6 + 0.07 * i
        data.append(add_gaps(X, Y, GAPS) if i == 1 else (X, Y))
    return data


class App(glotlib2.GLContextDelegate):
    def __init__(self, args):
        self.w = glotlib2.glfw.Window(1600, 1000, name='GLFW Test 12',
                                      msaa=args.msaa, delegate=self)
        self.plot = self.w.ctx.add_plot()
        self.plot.set_x_label('Seconds')

        data = make_data(args.nseries, args.days, args.rate)
        self.series = []
        for i, (X, Y) in enumerate(data):
            add = (self.plot.add_steps if args.steps and i % 2
                   else self.plot.add_lines)
            self.series.append(add(X=X, Y=Y, sorted_x=True))
        self.lod = True

        self.title_avg = None
        ctx = self.w.ctx
        tree_paint_gl = ctx._tree_paint_gl

        def timed_paint():
            GL.glFinish()
            t0 = time.perf_counter()
            tree_paint_gl()
            GL.glFinish()
            self.show_time(time.perf_counter() - t0)
        ctx._tree_paint_gl = timed_paint

        self.plot.snap_bounds()

    def show_time(self, dt):
        if self.title_avg is None:
            self.title_avg = dt
        self.title_avg += (dt - self.title_avg) * 0.1
        glfw.set_window_title(
            self.w.glfw_window,
            'GLFW Test 12: %.1f ms (avg %.1f ms)%s' %
            (dt * 1000, self.title_avg * 1000, '' if self.lod else ', no LOD'))

    def handle_key_press(self, key):
        if key == 'l':
            self.lod = not self.lod
            for s in self.series:
                s.lod_threshold = LOD_THRESHOLD if self.lod else math.inf
            self.w.ctx.mark_dirty()
        elif key == 'v':
            l, r = self.plot.x_axis.min, self.plot.x_axis.max
            ranges = [s.y_range(l, r) for s in self.series]
            ranges = [yr for yr in ranges if yr]
            if ranges:
                b = min(yr[0] for yr in ranges)
                t = max(yr[1] for yr in ranges)
                m = (t - b) * 0.025 or 0.5
                self.plot.set_y_lim(b - m, t + m)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--days', type=float, default=30)
    parser.add_argument('--rate', type=float, default=4)
    parser.add_argument('--nseries', type=int, default=5)
    parser.add_argument('--steps', action='store_true')
    parser.add_argument('--msaa', type=int)
    args = parser.parse_args()

    glotlib2.glfw.init_backend(msaa=args.msaa)
    App(args)
    glotlib2.glfw.interact()


if __name__ == '__main__':
    main()
