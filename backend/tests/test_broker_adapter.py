"""Rate limit and retry around a broker adapter (D21). The fake broker is scripted; no real broker
is chosen (D54)."""

from __future__ import annotations

import pytest

from app.core.errors import NotFoundError
from app.data.adapters.broker import (
    FakeBrokerAdapter,
    RateLimiter,
    ResilientAdapter,
    TransientBrokerError,
)
from app.data.types import FetchResult


def _limiter() -> RateLimiter:
    return RateLimiter(1000, clock=lambda: 0.0, sleep=lambda _s: None)


def test_rate_limiter_spaces_calls_at_the_configured_rate():
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(4, clock=lambda: now[0], sleep=sleep)
    for _ in range(3):
        limiter.acquire()
    assert sleeps == pytest.approx([0.25, 0.25])


def test_transient_errors_are_retried_with_exponential_backoff():
    sleeps: list[float] = []
    broker = FakeBrokerAdapter(
        [TransientBrokerError("429"), TransientBrokerError("503"), FetchResult(bars=[])]
    )
    adapter = ResilientAdapter(
        broker, limiter=_limiter(), attempts=3, base_delay=0.5, sleep=sleeps.append
    )

    result = adapter.fetch(symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="1d")

    assert result.bars == []
    assert broker.calls == 3
    assert sleeps == [0.5, 1.0]


def test_the_last_transient_error_is_raised_after_the_final_attempt():
    broker = FakeBrokerAdapter([TransientBrokerError("timeout"), TransientBrokerError("timeout")])
    adapter = ResilientAdapter(broker, limiter=_limiter(), attempts=2, sleep=lambda _s: None)

    with pytest.raises(TransientBrokerError):
        adapter.fetch(symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="1d")
    assert broker.calls == 2


def test_other_errors_are_not_retried():
    sleeps: list[float] = []
    broker = FakeBrokerAdapter([NotFoundError("gone")])
    adapter = ResilientAdapter(broker, limiter=_limiter(), sleep=sleeps.append)

    with pytest.raises(NotFoundError):
        adapter.fetch(symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="1d")
    assert broker.calls == 1 and sleeps == []


def test_the_wrapped_adapter_keeps_its_name():
    adapter = ResilientAdapter(FakeBrokerAdapter([]), limiter=_limiter())
    assert adapter.name == "fake_broker"
