"""When the Forex market trades (docs/17 §3.4).

The market runs 24 hours from Sunday 17:00 to Friday 17:00 New York time. A trading day runs
from 17:00 New York to the next 17:00 (the rollover), so a week has five daily bars and no
short Sunday bar. Named sessions (Sydney, Tokyo, London, New York) are local business hours.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytz

NEW_YORK = pytz.timezone("America/New_York")
ROLLOVER = time(17, 0)  # New York

# Local business hours of each centre. Overlaps follow from these.
SESSIONS: dict[str, tuple[str, time, time]] = {
    "sydney": ("Australia/Sydney", time(7, 0), time(16, 0)),
    "tokyo": ("Asia/Tokyo", time(9, 0), time(18, 0)),
    "london": ("Europe/London", time(8, 0), time(17, 0)),
    "new_york": ("America/New_York", time(8, 0), time(17, 0)),
}


def _ny(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("naive datetime; Forex times must carry a timezone")
    return ts.astimezone(NEW_YORK)


def is_open(ts: datetime) -> bool:
    """True from Sunday 17:00 to Friday 17:00 New York time."""
    ny = _ny(ts)
    weekday = ny.weekday()  # Monday is 0
    if weekday == 5:
        return False
    if weekday == 6:
        return ny.time() >= ROLLOVER
    if weekday == 4:
        return ny.time() < ROLLOVER
    return True


def trading_day(ts: datetime) -> date:
    """The trading day `ts` belongs to: the New York date of the rollover that ends it."""
    ny = _ny(ts)
    return ny.date() + timedelta(days=1) if ny.time() >= ROLLOVER else ny.date()


def day_open_utc(day: date) -> datetime:
    """Open of trading day `day`: 17:00 New York on the previous calendar day, as UTC."""
    opened = NEW_YORK.localize(datetime.combine(day - timedelta(days=1), ROLLOVER))
    return opened.astimezone(UTC)


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5


def active_sessions(ts: datetime) -> list[str]:
    """Names of the centres in business hours at `ts`, while the market is open."""
    if not is_open(ts):
        return []
    names = []
    for name, (zone, start, end) in SESSIONS.items():
        local = ts.astimezone(pytz.timezone(zone))
        if local.weekday() < 5 and start <= local.time() < end:
            names.append(name)
    return names


def rollovers_between(start: datetime, end: datetime) -> list[date]:
    """Trading days whose 17:00 New York rollover falls strictly between the two times: one per
    night held. A position opened or closed exactly at the rollover does not hold through it."""
    if end <= start:
        return []
    days: list[date] = []
    day = _ny(start).date()
    last = _ny(end).date()
    while day <= last:
        moment = NEW_YORK.localize(datetime.combine(day, ROLLOVER))
        if start < moment < end and day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def next_change(ts: datetime) -> datetime:
    """When the market next closes (if open now) or opens (if closed now), as UTC."""
    ny = _ny(ts)
    target_weekday = 4 if is_open(ts) else 6  # Friday close, Sunday open
    day = ny.date()
    for _ in range(8):
        moment = NEW_YORK.localize(datetime.combine(day, ROLLOVER))
        if day.weekday() == target_weekday and moment > ts:
            return moment.astimezone(UTC)
        day += timedelta(days=1)
    raise RuntimeError("no session change within a week")  # pragma: no cover
