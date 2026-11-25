"""Time helpers: store UTC, present IST (Decision D12/D18)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytz

IST = pytz.timezone("Asia/Kolkata")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("naive datetime; attach a timezone before converting")
    return dt.astimezone(timezone.utc)


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST)


def as_utc(dt: datetime) -> datetime:
    """Treat naive datetimes as UTC (DB drivers like SQLite return naive values)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)
