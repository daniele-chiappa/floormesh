"""Brute-force protection for logins: too many failures lock a key for a while."""

import math
from collections import deque
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from typing import Final

from floormesh.core.types import utc_now

SWEEP_ABOVE: Final = 10_000
"""Tracked keys beyond which expired entries are swept, bounding memory under attack."""


class LoginThrottledError(Exception):
    def __init__(self, retry_after: timedelta) -> None:
        seconds = math.ceil(retry_after.total_seconds())
        super().__init__(f"too many failed logins, retry in {seconds}s")
        self.retry_after = retry_after


class LoginThrottle:
    """At most `max_failures` failed logins per key (account, client address) per `window`.

    In memory: the backend is a single process (ADR-0005).
    """

    def __init__(
        self,
        *,
        max_failures: int = 10,
        window: timedelta = timedelta(minutes=15),
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self._clock = clock
        self._failures: dict[str, deque[datetime]] = {}

    def check(self, keys: Iterable[str]) -> None:
        now = self._clock()
        for key in keys:
            failures = self._recent(key, now)
            if len(failures) >= self.max_failures:
                raise LoginThrottledError(failures[0] + self.window - now)

    def failed(self, keys: Iterable[str]) -> None:
        now = self._clock()
        for key in keys:
            self._recent(key, now)
            self._failures.setdefault(key, deque()).append(now)
        if len(self._failures) > SWEEP_ABOVE:
            for key in list(self._failures):
                self._recent(key, now)

    def succeeded(self, key: str) -> None:
        self._failures.pop(key, None)

    @property
    def tracked(self) -> int:
        return len(self._failures)

    def _recent(self, key: str, now: datetime) -> deque[datetime]:
        failures = self._failures.get(key)
        if failures is None:
            return deque()
        while failures and failures[0] <= now - self.window:
            failures.popleft()
        if not failures:
            del self._failures[key]
        return failures
