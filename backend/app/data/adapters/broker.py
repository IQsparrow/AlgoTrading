"""Broker plumbing: rate limit and retry around any DataAdapter (D21). Provider open (D54)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from app.core.errors import NotFoundError
from app.data.adapters.base import DataAdapter
from app.data.types import FetchResult

T = TypeVar("T")


class TransientBrokerError(Exception):
    """Rate limit, timeout or server error from a broker. Retried; anything else is not."""


class RateLimiter:
    """Spaces calls at least 1/per_second apart. Injected clock and sleep keep it testable."""

    def __init__(
        self,
        per_second: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if per_second <= 0:
            raise ValueError("per_second must be positive")
        self._interval = 1.0 / per_second
        self._clock = clock
        self._sleep = sleep
        self._next_slot = 0.0

    def acquire(self) -> None:
        now = self._clock()
        slot = max(now, self._next_slot)
        if slot > now:
            self._sleep(slot - now)
        self._next_slot = slot + self._interval


def call_with_retry(
    call: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 0.5,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Exponential backoff on TransientBrokerError only. The last error is raised."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    for attempt in range(attempts):
        try:
            return call()
        except TransientBrokerError:
            if attempt == attempts - 1:
                raise
            sleep(base_delay * (2**attempt))
    raise AssertionError("unreachable")


class ResilientAdapter(DataAdapter):
    """Wraps any adapter with the rate limit and retry. The wrapped adapter keeps its name."""

    def __init__(
        self,
        inner: DataAdapter,
        *,
        limiter: RateLimiter,
        attempts: int = 3,
        base_delay: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.inner = inner
        self.name = inner.name
        self._limiter = limiter
        self._attempts = attempts
        self._base_delay = base_delay
        self._sleep = sleep

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        def once() -> FetchResult:
            self._limiter.acquire()
            return self.inner.fetch(symbol=symbol, exchange=exchange, timeframe=timeframe)

        return call_with_retry(
            once, attempts=self._attempts, base_delay=self._base_delay, sleep=self._sleep
        )


class FakeBrokerAdapter(DataAdapter):
    """Scripted responses for tests: each step is a FetchResult or an exception to raise."""

    name = "fake_broker"

    def __init__(self, script: list[FetchResult | Exception]) -> None:
        self._script = list(script)
        self.calls = 0

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        self.calls += 1
        if not self._script:
            raise NotFoundError("fake broker script is exhausted")
        step = self._script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step
