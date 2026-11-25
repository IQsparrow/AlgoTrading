"""Synthetic series, bucket alignment, and session-calendar invariants (pure logic, no DB)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN, is_trading_day
from app.core.time import IST, to_ist
from app.data.aggregate import aggregate, bucket_start, day_start_utc
from app.data.synthetic import (
    HISTORY_DAYS,
    MINUTE_DAYS,
    MINUTES_PER_SESSION,
    build_history,
    last_completed_session,
    minute_path,
    seed_price,
    trading_days_ending,
)
from app.data.timeframes import INTERVAL_SECONDS

SYMBOL = "TESTSYM"
NOW = IST.localize(datetime(2026, 11, 25, 10, 0))  # Wednesday, mid-session


@pytest.fixture(scope="module")
def history() -> dict:
    return build_history(SYMBOL, NOW)


def test_history_is_deterministic():
    a = build_history(SYMBOL, NOW)["1m"]
    b = build_history(SYMBOL, NOW)["1m"]
    assert [(x.ts_utc, x.close, x.volume) for x in a] == [(x.ts_utc, x.close, x.volume) for x in b]


def test_every_timeframe_is_present(history: dict):
    assert set(history) == set(INTERVAL_SECONDS)


def test_bars_are_valid_decimal_ohlc(history: dict):
    for timeframe, bars in history.items():
        assert bars, timeframe
        for b in bars:
            for value in (b.open, b.high, b.low, b.close, b.volume):
                assert isinstance(value, Decimal), timeframe
            assert b.low > 0
            assert b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high, (timeframe, b)
            assert b.volume >= 0


def test_minute_history_is_session_only(history: dict):
    minutes = history["1m"]
    assert len(minutes) == MINUTE_DAYS * MINUTES_PER_SESSION
    for bar in minutes:
        ist = to_ist(bar.ts_utc)
        assert is_trading_day(ist.date())
        assert SESSION_OPEN <= ist.time() < SESSION_CLOSE


def test_intraday_volume_is_conserved(history: dict):
    minute_volume = sum(b.volume for b in history["1m"])
    for timeframe in ("5m", "15m", "60m"):
        assert sum(b.volume for b in history[timeframe]) == minute_volume, timeframe


def test_five_minute_bar_count(history: dict):
    assert len(history["5m"]) == MINUTE_DAYS * MINUTES_PER_SESSION // 5


def test_daily_bar_matches_its_minutes(history: dict):
    minutes = history["1m"]
    for day_bar in history["1d"]:
        day = to_ist(day_bar.ts_utc).date()
        day_minutes = [m for m in minutes if to_ist(m.ts_utc).date() == day]
        if day_minutes:
            assert aggregate(day_minutes, "1d")[0] == day_bar


def test_no_bars_after_last_completed_session(history: dict):
    assert last_completed_session(NOW) == date(2026, 11, 24)
    last_minute = max(b.ts_utc for b in history["1m"])
    assert last_minute < day_start_utc(date(2026, 11, 25))
    assert max(b.ts_utc for b in history["1d"]) == day_start_utc(date(2026, 11, 24))


def test_history_spans_requested_trading_days():
    days = trading_days_ending(date(2026, 11, 24), HISTORY_DAYS)
    assert len(days) == HISTORY_DAYS
    assert days[-1] == date(2026, 11, 24)
    assert all(is_trading_day(d) for d in days)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (
            IST.localize(datetime(2026, 11, 25, 15, 30)),
            date(2026, 11, 25),
        ),  # after close: today is complete
        (IST.localize(datetime(2026, 11, 25, 9, 0)), date(2026, 11, 24)),  # before open: yesterday
        (IST.localize(datetime(2026, 11, 28, 12, 0)), date(2026, 11, 27)),  # Saturday: Friday
    ],
)
def test_last_completed_session_rules(now: datetime, expected: date):
    assert last_completed_session(now) == expected


def test_bucket_alignment_uses_session_open():
    def ist(h: int, m: int, s: int = 0) -> datetime:
        return IST.localize(datetime(2026, 11, 25, h, m, s))

    assert to_ist(bucket_start(ist(10, 14), "60m")) == ist(9, 15)
    assert to_ist(bucket_start(ist(10, 15), "60m")) == ist(10, 15)
    assert to_ist(bucket_start(ist(9, 19, 59), "5m")) == ist(9, 15)
    assert to_ist(bucket_start(ist(9, 20), "5m")) == ist(9, 20)
    assert to_ist(bucket_start(ist(15, 29), "1d")) == ist(0, 0)


def test_minute_path_is_a_prefix_of_a_longer_path():
    start = IST.localize(datetime(2026, 11, 25, 10, 0))
    prev = seed_price(SYMBOL)
    short = minute_path(SYMBOL, start, prev, 5)
    full = minute_path(SYMBOL, start, prev, 12)
    assert short.open == full.open
    assert full.high >= short.high
    assert full.low <= short.low
