"""Bucket alignment and OHLCV aggregation shared by synthetic history and the live feed.

Intraday buckets align to the NSE session open (09:15 IST). Daily bars start at IST midnight.
Money stays Decimal; volume is summed as Decimal.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from app.core.sessions import SESSION_OPEN
from app.core.time import IST, to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import RawBar


def interval(timeframe: str) -> timedelta:
    return timedelta(seconds=INTERVAL_SECONDS[timeframe])


def day_start_utc(day) -> datetime:
    """IST midnight of the given date, as aware UTC (the open time of that day's 1d bar)."""
    return IST.localize(datetime.combine(day, time.min)).astimezone(timezone.utc)


def bucket_start(ts: datetime, timeframe: str) -> datetime:
    """Start (UTC) of the bucket that contains `ts`."""
    ist = to_ist(ts)
    if timeframe == "1d":
        return day_start_utc(ist.date())
    open_ist = IST.localize(datetime.combine(ist.date(), SESSION_OPEN))
    buckets = (ist - open_ist) // interval(timeframe)  # floor division, works for any offset
    return (open_ist + buckets * interval(timeframe)).astimezone(timezone.utc)


def aggregate(bars: Iterable[RawBar], timeframe: str) -> list[RawBar]:
    """Combine ordered 1m bars into `timeframe` bars. Empty input gives an empty list."""
    groups: dict[datetime, list[RawBar]] = {}
    for bar in sorted(bars, key=lambda b: b.ts_utc):
        groups.setdefault(bucket_start(bar.ts_utc, timeframe), []).append(bar)

    out: list[RawBar] = []
    for start, members in sorted(groups.items()):
        out.append(
            RawBar(
                ts_utc=start,
                open=members[0].open,
                high=max(m.high for m in members),
                low=min(m.low for m in members),
                close=members[-1].close,
                volume=sum((m.volume for m in members), Decimal(0)),
            )
        )
    return out
