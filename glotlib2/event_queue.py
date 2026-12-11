import threading
from collections import deque
from functools import partial


class EventQueue:
    '''
    Class to defer function calls to a later time.
    '''
    def __init__(self):
        self.lock = threading.Lock()
        self.queue = deque()

    def enqueue(self, func, *args, **kwargs):
        deferred_call = partial(func, *args, **kwargs)
        with self.lock:
            self.queue.append(deferred_call)

    def process(self, max_rounds=8, on_empty=None):
        '''
        Runs the deferred calls.  Calls deferred while they run also run, in
        later rounds, so that whatever is drawn next sees all their effects:
        a view change that renormalizes a series defers re-uploading its
        data, and drawing before the upload would draw the old data with the
        new matrices.  Calls still deferred after max_rounds rounds are left
        for the next call, so a call that always defers another can't hang.

        Returns True once the queue is empty, after calling on_empty, if
        given, with the lock held: nothing can be enqueued between finding
        the queue empty and the call.  Returns False if calls are left.
        '''
        rounds = 0
        while True:
            with self.lock:
                if not self.queue:
                    if on_empty is not None:
                        on_empty()
                    return True
                if rounds == max_rounds:
                    return False
                local_queue = self.queue
                self.queue = deque()

            for deferred_call in local_queue:
                deferred_call()
            rounds += 1
