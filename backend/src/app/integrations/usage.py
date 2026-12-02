"""In-memory daily cap on external calls (resets at the UTC day change and on restart)."""

import threading
from datetime import date, datetime, timezone
from typing import Callable

from app.core.settings import settings


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


class DailyCallCounter:
    def __init__(self, today: Callable[[], date] = _utc_today):
        self._today = today
        self._lock = threading.Lock()
        self._day = today()
        self._count = 0

    def try_acquire(self) -> bool:
        """Count one call if the daily cap allows it."""
        with self._lock:
            day = self._today()
            if day != self._day:
                self._day, self._count = day, 0
            if self._count >= settings.EXTERNAL_DAILY_CALL_CAP:
                return False
            self._count += 1
            return True

    def reset(self) -> None:
        with self._lock:
            self._day, self._count = self._today(), 0


counter = DailyCallCounter()


def try_acquire() -> bool:
    return counter.try_acquire()


def reset() -> None:
    counter.reset()
