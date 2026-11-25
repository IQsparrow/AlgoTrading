"""NSE/BSE session + holiday helpers (Decision D18). Used by data/backtest/paper/risk."""
from __future__ import annotations

from datetime import date, datetime, time

from .time import IST, to_ist

# NSE/BSE equity regular session (IST)
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)

# Minimal starter holiday set; replace with a maintained calendar loader at M2.
_HOLIDAYS: set[date] = set()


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


def load_holidays(days: set[date]) -> None:
    """Populate the holiday set (e.g. from exchange calendar ingest at M2)."""
    _HOLIDAYS.clear()
    _HOLIDAYS.update(days)
