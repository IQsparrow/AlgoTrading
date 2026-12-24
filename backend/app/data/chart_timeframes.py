"""Chart timeframes built on read from stored bars (C-2, D131, docs/16 section 7).

Stored timeframes (1m, 3m, 5m, 15m, 30m, 60m, 1d) are read as they are. Any other chart timeframe
is made from the largest stored timeframe that divides it:

- `Nm` (N = 1 to 375 minutes): buckets start at 09:15 IST every day and never cross a day, so
  the last bucket of a day may be shorter (75m: 09:15, 10:30, 11:45, 13:00, 14:15).
- `1w`: daily bars grouped by IST week (Monday start). `1mo`, `3mo`, `6mo`, `12mo`: by IST
  calendar month, quarter (Jan, Apr, Jul, Oct), half year (Jan, Jul) and year. The bar time is the
  first trading day in the group.

Open is the first open, close the last close, high and low the extremes, volume the sum, open
interest the last known value, and quality flags are joined. Money stays Decimal. Derived bars
are transient `Candle` objects; nothing is written.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.sessions import SESSION_OPEN
from app.core.time import IST, as_utc, to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import Candle

MAX_MINUTES = 375  # one NSE session, 09:15 to 15:30
STORED_MINUTES = (60, 30, 15, 5, 3, 1)  # largest first: the base is the largest divisor
CALENDAR = ("1w", "1mo", "3mo", "6mo", "12mo")
# Daily bars in one calendar bucket at most, used to size the base read.
CALENDAR_FACTOR = {"1w": 7, "1mo": 23, "3mo": 66, "6mo": 132, "12mo": 264}
MAX_BASE_ROWS = 200_000
_MINUTES = re.compile(r"^([1-9][0-9]{0,2})m$")


@dataclass(frozen=True)
class ChartTimeframe:
    code: str
    base: str  # a stored timeframe
    factor: int  # base bars per derived bar, at most

    @property
    def stored(self) -> bool:
        return self.code == self.base

    @property
    def minutes(self) -> int:
        """Bucket length in minutes for an intraday timeframe (0 for daily and calendar ones)."""
        if self.code in CALENDAR or self.code == "1d":
            return 0
        return int(self.code[:-1])


def parse_chart_timeframe(code: str) -> ChartTimeframe:
    """The chart timeframe for `code`, or a 422 naming what is allowed."""
    if code in INTERVAL_SECONDS:
        return ChartTimeframe(code=code, base=code, factor=1)
    if code in CALENDAR:
        return ChartTimeframe(code=code, base="1d", factor=CALENDAR_FACTOR[code])
    match = _MINUTES.match(code)
    if match is not None:
        minutes = int(match.group(1))
        if minutes <= MAX_MINUTES:
            base = next(m for m in STORED_MINUTES if minutes % m == 0)
            return ChartTimeframe(code=code, base=f"{base}m", factor=minutes // base)
    raise ValidationError(
        f"unsupported chart timeframe {code!r}: use 1 to {MAX_MINUTES} minutes as 'Nm', "
        "or 1d, 1w, 1mo, 3mo, 6mo, 12mo",
        details={"timeframe": code},
    )


def intraday_bucket_start(ts: datetime, minutes: int) -> datetime:
    """Start (UTC) of the `minutes` bucket holding `ts`, counted from 09:15 IST that day."""
    ist = to_ist(ts)
    open_ist = IST.localize(datetime.combine(ist.date(), SESSION_OPEN))
    step = timedelta(minutes=minutes)
    return (open_ist + ((ist - open_ist) // step) * step).astimezone(UTC)


def _calendar_key(ts: datetime, code: str) -> date:
    day = to_ist(ts).date()
    if code == "1w":
        return day - timedelta(days=day.weekday())
    months = int(code[:-2])  # 1, 3, 6 or 12: calendar months, quarters, halves, years
    first_month = (day.month - 1) // months * months + 1
    return date(day.year, first_month, 1)


def resample(rows: Sequence[Candle], tf: ChartTimeframe) -> list[Candle]:
    """Combine ascending base rows into `tf` bars. Stored timeframes come back unchanged."""
    if tf.stored:
        return list(rows)
    groups: dict[object, list[Candle]] = {}
    order: list[object] = []
    for row in rows:
        ts = as_utc(row.ts_utc)
        key: object = (
            _calendar_key(ts, tf.code)
            if tf.code in CALENDAR
            else intraday_bucket_start(ts, tf.minutes)
        )
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(row)
    return [_combine(groups[key], key, tf) for key in order]


def _combine(members: list[Candle], key: object, tf: ChartTimeframe) -> Candle:
    first, last = members[0], members[-1]
    start = as_utc(first.ts_utc) if tf.code in CALENDAR else key
    assert isinstance(start, datetime)
    flags = sorted({f for m in members for f in (m.quality_flags or "").split(",") if f})
    known_oi = [m.open_interest for m in members if m.open_interest is not None]
    return Candle(
        instrument_id=first.instrument_id,
        timeframe=tf.code,
        ts_utc=start,
        open=first.open,
        high=max(m.high for m in members),
        low=min(m.low for m in members),
        close=last.close,
        volume=sum((m.volume for m in members), Decimal(0)),
        open_interest=known_oi[-1] if known_oi else None,
        quality_flags=",".join(flags),
    )


def load_chart_rows(
    db: Session,
    instrument_id: str,
    code: str,
    *,
    start: datetime | None,
    end: datetime | None,
    limit: int,
) -> list[Candle]:
    """Up to `limit` bars of `code`, ascending.

    With `start`: the earliest bars at or after it (forward window). Without: the latest bars up to
    `end` or now (backward window). A derived bucket at the far edge of the read that may be cut
    off (the read hit its row limit there) is dropped, so a page never shows a short bar.
    """
    tf = parse_chart_timeframe(code)
    base_limit = min(limit * tf.factor + tf.factor, MAX_BASE_ROWS) if not tf.stored else limit
    stmt = select(Candle).where(Candle.instrument_id == instrument_id, Candle.timeframe == tf.base)
    if end is not None:
        stmt = stmt.where(Candle.ts_utc <= end)
    if start is not None:
        base = list(
            db.scalars(
                stmt.where(Candle.ts_utc >= start).order_by(Candle.ts_utc.asc()).limit(base_limit)
            ).all()
        )
    else:
        base = list(
            reversed(db.scalars(stmt.order_by(Candle.ts_utc.desc()).limit(base_limit)).all())
        )
    if tf.stored:
        return base
    bars = resample(base, tf)
    if len(base) == base_limit and bars:
        bars = bars[:-1] if start is not None else bars[1:]
    return bars[:limit] if start is not None else bars[-limit:]
