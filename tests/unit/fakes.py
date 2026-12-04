import numpy as np


class FakeContext:
    '''
    Stands in for a GLContext: drops the GL work a series defers to the next
    frame, so that series can be made and changed without a window.
    '''
    def _defer(self, f, *args, **kwargs):
        pass

    def mark_dirty(self):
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
