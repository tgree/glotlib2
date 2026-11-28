'''
Tick scalers choose the factor that a plot divides its tick values by, so
that the tick labels stay short.  A scaler is any callable

    scaler(lo, hi, cur) -> factor

where lo and hi are the axis limits in data units and cur is the factor it
returned last time, or None on the first call.  The plot calls it whenever
it regenerates its ticks and calls the delegate's
handle_h_tick_factor_changed() or handle_v_tick_factor_changed() when the
factor changes, including the first time.  Scalers run while the plot is
drawn, so they must not raise.
'''
import math


# 10.0 ** e is a normal float for |e| <= 306; SIScaler never goes further.
FLOAT_MAX_EXP = 306


def no_op_scaler(_lo, _hi, _cur):
    '''
    Never scales the tick values.
    '''
    return 1


class SIScaler:
    '''
    Scales tick values by powers of 1000 (SI prefixes), with hysteresis so
    the units don't flip back and forth while panning near a boundary.

    The current factor is kept while the larger of |lo| and |hi|, divided by
    it, stays in [lo_thresh, hi_thresh).  Otherwise the factor becomes the
    power of 1000 that puts that magnitude in [1, 1000), with its exponent
    clamped to [min_exp, max_exp].  For the hysteresis to work, lo_thresh
    must be at most 1 and hi_thresh at least 1000.

    The exponent of the current factor (e.g. 3 for kilo, -6 for micro) is
    available from units_exp(), so the client can label the axis with
    whichever prefixes it supports.  The scaler keeps state, so use a
    separate SIScaler for each axis.
    '''
    def __init__(self, min_exp=-9, max_exp=12, lo_thresh=0.1, hi_thresh=1e4):
        if min_exp % 3 or max_exp % 3:
            raise ValueError('SIScaler exponents must be multiples of 3.')
        if min_exp > max_exp:
            raise ValueError('SIScaler min_exp must not exceed max_exp.')
        if not 0 < lo_thresh <= 1 or hi_thresh < 1000:
            raise ValueError('SIScaler needs 0 < lo_thresh <= 1 and '
                             'hi_thresh >= 1000.')
        self.min_exp   = min_exp
        self.max_exp   = max_exp
        self.lo_thresh = lo_thresh
        self.hi_thresh = hi_thresh
        self.exp       = None

    def units_exp(self):
        '''
        Exponent of the current factor (a multiple of 3), or None before the
        first call.
        '''
        return self.exp

    def _clamp(self, exp):
        exp = max(self.min_exp, min(exp, self.max_exp))
        return max(-FLOAT_MAX_EXP, min(exp, FLOAT_MAX_EXP))

    def __call__(self, lo, hi, cur):
        if cur is None:
            self.exp = None

        # A zero-width or non-finite view has no magnitude to go by: keep
        # the current units, or start out unscaled.
        mag = max(abs(lo), abs(hi))
        if mag == 0 or not math.isfinite(mag):
            if self.exp is None:
                self.exp = self._clamp(0)
            return 10.0 ** self.exp

        if (self.exp is not None and
                self.lo_thresh <= mag / 10.0 ** self.exp < self.hi_thresh):
            return 10.0 ** self.exp

        self.exp = self._clamp(3 * math.floor(math.log10(mag) / 3))
        return 10.0 ** self.exp
