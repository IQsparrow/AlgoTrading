"""Expiry calendar (docs/19 1b-a). Weekday is an argument. Holidays shift to the previous trading
day."""

from __future__ import annotations

from datetime import date

from app.core.sessions import load_holidays
from app.fno.expiry import (
    entry_blocked,
    monthly_expiries,
    resolve_expiry,
    trading_days_before,
    weekly_expiries,
)


def test_a_holiday_expiry_moves_to_the_previous_trading_day():
    holiday = date(2026, 1, 15)  # Thursday
    load_holidays({holiday})
    try:
        assert resolve_expiry(holiday) == date(2026, 1, 14)
        assert resolve_expiry(date(2026, 1, 14)) == date(2026, 1, 14)
    finally:
        load_holidays(set())


def test_monday_and_thursday_expiries_are_different():
    start, end = date(2026, 1, 1), date(2026, 1, 31)
    mondays = weekly_expiries(start, end, 0)
    thursdays = weekly_expiries(start, end, 3)
    assert mondays and thursdays
    assert mondays != thursdays
    assert all(day.weekday() == 0 for day in mondays)
    assert all(day.weekday() == 3 for day in thursdays)


def test_entry_is_blocked_on_expiry_and_the_prior_trading_day():
    expiry = date(2026, 1, 15)
    assert entry_blocked(date(2026, 1, 15), expiry, 1) is True
    assert entry_blocked(date(2026, 1, 14), expiry, 1) is True
    assert entry_blocked(date(2026, 1, 13), expiry, 1) is False
    assert entry_blocked(date(2026, 1, 13), None, 1) is False
    assert trading_days_before(expiry, 2) == date(2026, 1, 13)


def test_monthly_expiry_is_the_last_weekday_of_the_month():
    found = monthly_expiries(date(2026, 1, 1), date(2026, 1, 31), 3)
    assert found == [date(2026, 1, 29)]
