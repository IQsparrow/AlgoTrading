"""NSE/BSE session + holiday helpers (Decision D18). Used by data/backtest/paper/risk."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta

from .time import IST, as_utc, to_ist

# NSE/BSE equity regular session (IST)
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)

# Exchange holidays, entered by the server owner (D102). Empty until they are entered: every
# weekday then counts as a trading day, and the API says the calendar is not loaded.
_HOLIDAYS: dict[date, str] = {}
MAX_LOOKAHEAD_DAYS = 30


def is_trading_day(d: date) -> bool:
    if d.weekday() >= 5:  # Sat/Sun
        return False
    return d not in _HOLIDAYS


def is_market_open(dt: datetime | None = None) -> bool:
    """True if the given instant (any tz; default now) is within the IST equity session."""
    from .time import now_utc

    ist = to_ist(dt or now_utc())
    if not is_trading_day(ist.date()):
        return False
    return SESSION_OPEN <= ist.time() <= SESSION_CLOSE


def load_holidays(days: set[date] | Mapping[date, str]) -> None:
    """Replace the holiday calendar. A plain set is accepted; names then stay empty."""
    _HOLIDAYS.clear()
    if isinstance(days, Mapping):
        _HOLIDAYS.update(days)
    else:
        _HOLIDAYS.update({day: "" for day in days})


def holidays_loaded() -> bool:
    return bool(_HOLIDAYS)


def holiday_name(d: date) -> str | None:
    """The holiday's name, "" when it has none, or None when the day is not a holiday."""
    return _HOLIDAYS.get(d)


def _at(d: date, t: time) -> datetime:
    return as_utc(IST.localize(datetime.combine(d, t)))


def next_open(dt: datetime) -> datetime | None:
    """When the next session opens after `dt` (UTC). None if none is found in the look-ahead."""
    ist = to_ist(dt)
    for offset in range(MAX_LOOKAHEAD_DAYS + 1):
        day = ist.date() + timedelta(days=offset)
        if not is_trading_day(day):
            continue
        opens = _at(day, SESSION_OPEN)
        if opens > as_utc(dt):
            return opens
    return None


def market_status(dt: datetime) -> dict[str, object]:
    """The equity session state at `dt`, for display. Derived only from the calendar above."""
    ist = to_ist(dt)
    today = ist.date()
    is_open = is_market_open(dt)
    upcoming = next_open(dt)
    name = holiday_name(today)
    return {
        "exchange": "NSE",
        "open": is_open,
        "trading_day": is_trading_day(today),
        "session_open": SESSION_OPEN.strftime("%H:%M"),
        "session_close": SESSION_CLOSE.strftime("%H:%M"),
        "now_ist": ist.isoformat(),
        "closes_at": _at(today, SESSION_CLOSE).isoformat() if is_open else None,
        "next_open_at": None if upcoming is None else upcoming.isoformat(),
        "holiday": None if name is None else (name or "Exchange holiday"),
        "holidays_loaded": holidays_loaded(),
    }
