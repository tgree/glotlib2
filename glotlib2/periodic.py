import time
import threading
from functools import partial


class Ticker:
    '''
    Periodically calls the specified function.
    '''
    def __init__(self, interval, func, *args, **kwargs):
        self.deferred_call = partial(func, *args, **kwargs)
        self.interval = interval
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.ticker_loop, daemon=True)
        self.thread.start()

    def stop(self):
        '''
        Stops calling the function and waits for the ticker's thread to exit.
        Must not be called from the function itself.
        '''
        self.stop_event.set()
        self.thread.join()

    def ticker_loop(self):
        next_deadline = time.monotonic()
        while not self.stop_event.is_set():
            next_deadline += self.interval

            self.deferred_call()

            now = time.monotonic()
            if next_deadline >= now:
                self.stop_event.wait(next_deadline - now)
            else:
                next_deadline = now
