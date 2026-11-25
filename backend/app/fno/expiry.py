"""NSE-style expiry calendar (IST dates). Pure.

Expiry that lands on a weekend or an exchange holiday moves to the previous trading day.
The expiry weekday is an argument: do not hard-code one. Holiday data comes from
`app.core.sessions`.
"""

from __future__ import annotations

from datetime import date, timedelta

from app.core.sessions import is_trading_day


def previous_trading_day(day: date) -> date:
    cursor = day
    while not is_trading_day(cursor):
        cursor -= timedelta(days=1)
    return cursor


def resolve_expiry(nominal: date) -> date:
    """Shift a nominal expiry onto a trading day. A trading day is unchanged."""
    return previous_trading_day(nominal)


def trading_days_between(trade_date: date, expiry: date) -> int:
    """Trading days strictly after `trade_date` and on or before `expiry`. Zero on the expiry
    day."""
    if trade_date >= expiry:
        return 0
    count = 0
    cursor = trade_date + timedelta(days=1)
    while cursor <= expiry:
        if is_trading_day(cursor):
            count += 1
        cursor += timedelta(days=1)
    return count


def trading_days_before(expiry: date, n: int) -> date:
    """The trading day `n` sessions before `expiry`. `n` <= 0 returns `expiry` itself (resolved)."""
    cursor = resolve_expiry(expiry)
    left = n
    while left > 0:
        cursor -= timedelta(days=1)
        if is_trading_day(cursor):
            left -= 1
    return cursor


def entry_blocked(trade_date: date, expiry: date | None, no_entry_days: int) -> bool:
    """True when a new entry in this contract is inside the no-entry window, or the contract
    is dead.

    `no_entry_days` of 1 blocks the expiry day and the trading day before it
    (`trading_days_between` <= 1). A missing expiry never blocks (equity).
    """
    if expiry is None:
        return False
    if trade_date > expiry:
        return True
    return trading_days_between(trade_date, expiry) <= no_entry_days


def weekly_expiries(start: date, end: date, weekday: int) -> list[date]:
    """Every `weekday` in [start, end], shifted to the previous trading day when it is closed."""
    if weekday < 0 or weekday > 4:
        raise ValueError("weekday must be 0 (Monday) through 4 (Friday)")
    if end < start:
        return []
    cursor = start
    while cursor.weekday() != weekday:
        cursor += timedelta(days=1)
        if cursor > end:
            return []
    out: list[date] = []
    while cursor <= end:
        expiry = resolve_expiry(cursor)
        if start <= expiry <= end and (not out or out[-1] != expiry):
            out.append(expiry)
        cursor += timedelta(days=7)
    return out


def monthly_expiries(start: date, end: date, weekday: int) -> list[date]:
    """Last `weekday` of each month that overlaps [start, end], holiday-shifted."""
    if end < start:
        return []
    out: list[date] = []
    year, month = start.year, start.month
    while date(year, month, 1) <= end:
        if month == 12:
            next_month = date(year + 1, 1, 1)
        else:
            next_month = date(year, month + 1, 1)
        nominal = next_month - timedelta(days=1)
        while nominal.weekday() != weekday:
            nominal -= timedelta(days=1)
        expiry = resolve_expiry(nominal)
        if start <= expiry <= end and (not out or out[-1] != expiry):
            out.append(expiry)
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return out
