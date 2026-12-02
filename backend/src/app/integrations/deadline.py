"""An overall time budget for a request, and a way to run a provider call inside it.

`run_within` runs the call in a small shared worker pool and stops waiting when the
budget is spent. The abandoned call is not killed; it is still bounded by its own
client timeout (and nothing retries it).
"""

import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Callable, TypeVar

T = TypeVar("T")

_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix="provider")


class DeadlineExceeded(Exception):
    """The time budget ran out before the call finished."""


class Deadline:
    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())

    def expired(self) -> bool:
        return self.remaining() <= 0

    def budget(self, cap: float | None = None) -> float:
        """The time one call may take: `cap`, but never more than what is left."""
        left = self.remaining()
        return left if cap is None else min(cap, left)


def run_within(fn: Callable[[], T], deadline: Deadline, cap: float | None = None) -> T:
    """Run `fn`, waiting at most min(cap, remaining) seconds. Its own exceptions propagate."""
    timeout = deadline.budget(cap)
    if timeout <= 0:
        raise DeadlineExceeded
    future = _executor.submit(fn)
    done, _ = wait([future], timeout=timeout)
    if not done:
        future.cancel()
        raise DeadlineExceeded
    return future.result()
