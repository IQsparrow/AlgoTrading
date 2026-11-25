"""Unit tests for data-quality validation (no database)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.core.time import IST
from app.data.quality import FLAG_GAP, FLAG_OFF_SESSION, FLAG_OUTLIER, validate_bars
from app.data.types import RawBar


def ist(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return IST.localize(datetime(y, mo, d, h, mi)).astimezone(timezone.utc)


def mk(
    ts: datetime,
    o: str = "100",
    h: str = "101",
    lo: str = "99",
    c: str = "100",
    v: str = "1000",
) -> RawBar:
    return RawBar(
        ts_utc=ts,
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(lo),
        close=Decimal(c),
        volume=Decimal(v),
    )


def test_duplicates_are_dropped_keeping_first():
    t = ist(2025, 11, 24, 9, 15)
    clean, report = validate_bars([mk(t), mk(t, c="100.5")], "15m")
    assert len(clean) == 1
    assert clean[0].close == Decimal("100")
    assert report.duplicates_dropped == 1


def test_invalid_ohlc_is_dropped():
    t = ist(2025, 11, 24, 9, 15)
    high_below_low = mk(t, h="98", lo="99")
    close_above_high = mk(t + timedelta(minutes=15), c="102")  # close > high (101)
    zero_price = mk(t + timedelta(minutes=30), o="0")
    clean, report = validate_bars([high_below_low, close_above_high, zero_price], "15m")
    assert clean == []
    assert report.invalid_ohlc_dropped == 3


def test_output_is_sorted_by_time():
    t0 = ist(2025, 11, 24, 9, 15)
    t1 = t0 + timedelta(minutes=15)
    clean, _ = validate_bars([mk(t1), mk(t0)], "15m")
    assert [b.ts_utc for b in clean] == [t0, t1]


def test_intraday_gap_within_session_is_flagged():
    t0 = ist(2025, 11, 24, 9, 15)
    t1 = ist(2025, 11, 24, 9, 45)  # 09:30 bar missing
    clean, report = validate_bars([mk(t0), mk(t1)], "15m")
    assert clean[1].flags == (FLAG_GAP,)
    assert report.gaps == 1


def test_no_gap_across_sessions():
    day1_close = ist(2025, 11, 24, 15, 15)
    day2_open = ist(2025, 11, 25, 9, 15)
    clean, report = validate_bars([mk(day1_close), mk(day2_open)], "15m")
    assert clean[1].flags == ()
    assert report.gaps == 0


def test_large_close_to_close_move_is_flagged_not_dropped():
    t0 = ist(2025, 11, 24, 9, 15)
    t1 = t0 + timedelta(minutes=15)
    spike = mk(t1, o="100", h="126", lo="100", c="125")  # +25% from prior close 100
    clean, report = validate_bars([mk(t0), spike], "15m")
    assert len(clean) == 2
    assert clean[1].flags == (FLAG_OUTLIER,)
    assert report.outliers == 1


def test_intraday_bar_outside_session_is_flagged():
    clean, report = validate_bars([mk(ist(2025, 11, 24, 8, 0))], "15m")
    assert clean[0].flags == (FLAG_OFF_SESSION,)
    assert report.off_session == 1


def test_daily_bars_are_not_session_checked():
    clean, report = validate_bars([mk(ist(2025, 11, 24, 0, 0))], "1d")
    assert clean[0].flags == ()
    assert report.off_session == 0


def test_daily_gap_flagged_after_long_break():
    d0 = ist(2025, 11, 24)
    d1 = ist(2025, 12, 10)  # weeks later
    clean, report = validate_bars([mk(d0), mk(d1)], "1d")
    assert clean[1].flags == (FLAG_GAP,)
    assert report.gaps == 1
