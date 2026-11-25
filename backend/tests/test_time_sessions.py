"""UTC storage + IST session context + market-open logic. (D18)"""
from datetime import datetime, timezone

from app.core.sessions import is_market_open, is_trading_day
from app.core.time import to_ist, to_utc


def test_to_ist_offset():
    utc_noon = datetime(2026, 1, 5, 6, 45, tzinfo=timezone.utc)  # 12:15 IST
    ist = to_ist(utc_noon)
    assert ist.hour == 12 and ist.minute == 15


def test_to_utc_requires_tz():
    aware = datetime(2026, 1, 5, 12, 15, tzinfo=timezone.utc)
    assert to_utc(aware).tzinfo == timezone.utc


def test_weekend_not_trading():
    # 2026-01-03 is a Saturday
    assert is_trading_day(datetime(2026, 1, 3).date()) is False


def test_market_open_within_session():
    # 2026-01-05 is a Monday, 10:00 IST = 04:30 UTC
    dt = datetime(2026, 1, 5, 4, 30, tzinfo=timezone.utc)
    assert is_market_open(dt) is True


def test_market_closed_before_open():
    dt = datetime(2026, 1, 5, 3, 0, tzinfo=timezone.utc)  # 08:30 IST
    assert is_market_open(dt) is False
