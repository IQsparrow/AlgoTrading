"""Closed bars of running bots, sent by the bridge as they close (docs/29 section 13).

A live bar is stored exactly like a loaded one (`fx_mt5`, mid price, never changed), and is
refused while it is still forming. A bar whose predecessor is missing is a gap: the bot pauses its
entries until history has filled it, and no indicator is computed across it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import as_utc
from app.db.models import Candle, Instrument, Mt5Connection, Mt5Deployment, Mt5Symbol
from app.mt5 import MT5_EXCHANGE, clean, history
from app.mt5 import orders as order_flow

LIVE_MAX = 10  # bars in one call; more than this is a catch-up, which the app does not want
WATCHING = ("starting", "running", "paused")
SAMPLE_EVERY = 1800  # seconds between the points tested for "was the market open"
SAMPLE_MAX = 3000


def latest_bar(db: Session, row: Mt5Connection, symbol: str, timeframe: str) -> int | None:
    """The opening time (UTC epoch seconds) of the newest bar stored for the series."""
    instrument = _instrument(db, row, symbol)
    if instrument is None:
        return None
    found = db.scalar(
        select(func.max(Candle.ts_utc)).where(
            Candle.instrument_id == instrument.id,
            Candle.timeframe == history.TIMEFRAMES[timeframe][0],
        )
    )
    return None if found is None else int(as_utc(found).timestamp())


def wanted(db: Session, row: Mt5Connection) -> list[dict[str, Any]]:
    """The series the reply asks the bridge to send closed bars for, each with the opening time of
    the newest bar the app holds, so a restarted bridge carries on from there (None: no bar yet)."""
    found = db.execute(
        select(Mt5Deployment.symbol, Mt5Deployment.timeframe)
        .where(Mt5Deployment.connection_id == row.id, Mt5Deployment.status.in_(WATCHING))
        .distinct()
        .order_by(Mt5Deployment.symbol, Mt5Deployment.timeframe)
    )
    return [
        {"symbol": s, "timeframe": t, "last": latest_bar(db, row, s, t)} for s, t in found.all()
    ]


def check_live(
    symbol: Mt5Symbol,
    timeframe: str,
    raw: list[Any],
    now: datetime,
    offset_seconds: int | None = None,
) -> list[clean.Bar]:
    """Every bar is checked before any is stored: closed, on the timeframe's grid, ascending. The
    grid is the broker's: a bar opens on a multiple of the timeframe in server time."""
    if timeframe not in history.TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(history.TIMEFRAMES)}")
    if not symbol.active:
        raise ValidationError("symbol does not exist or is not active on this connection")
    if not raw:
        raise ValidationError("send at least one bar")
    if len(raw) > LIVE_MAX:
        raise ValidationError(f"at most {LIVE_MAX} bars in one call")
    seconds = history.TIMEFRAMES[timeframe][1]
    now_s = int(now.timestamp())
    seen: dict[int, clean.Bar] = {}
    for item in raw:
        bar = clean.clean_bar(item)
        if (bar.time + (offset_seconds or 0)) % seconds != 0:
            raise ValidationError(f"a {timeframe} bar must open on the timeframe's grid")
        if bar.time + seconds > now_s:
            raise ValidationError("a bar that is still forming cannot be stored")
        seen.setdefault(bar.time, bar)
    return sorted(seen.values(), key=lambda b: b.time)


def store(db: Session, row: Mt5Connection, symbol: str, timeframe: str, bar: clean.Bar) -> bool:
    """Store one live bar. False when it was already held (a repeat, or loaded by history)."""
    try:
        added = history.store_bars(db, row, symbol, timeframe, [bar])
        db.commit()
    except IntegrityError:  # a history chunk stored it at the same moment
        db.rollback()
        return False
    return added == 1


def _instrument(db: Session, row: Mt5Connection, symbol: str) -> Instrument | None:
    return db.scalar(
        select(Instrument).where(
            Instrument.exchange == MT5_EXCHANGE,
            Instrument.instrument_token == row.id,
            Instrument.symbol == symbol,
        )
    )


def previous_bar(
    db: Session, row: Mt5Connection, symbol: str, timeframe: str, before: datetime
) -> datetime | None:
    """The opening time of the latest stored bar earlier than `before`."""
    instrument = _instrument(db, row, symbol)
    if instrument is None:
        return None
    found = db.scalar(
        select(Candle.ts_utc)
        .where(
            Candle.instrument_id == instrument.id,
            Candle.timeframe == history.TIMEFRAMES[timeframe][0],
            Candle.ts_utc < before,
        )
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )
    return None if found is None else as_utc(found)


def is_gap(sym: Mt5Symbol, timeframe: str, previous: datetime | None, current: datetime) -> bool:
    """True when bars are missing between `previous` and `current` while the market was open.
    A weekend or a closed session is not a gap. With no earlier bar at all there is nothing to
    compare, and the warm-up check refuses the bot instead."""
    if previous is None:
        return False
    seconds = history.TIMEFRAMES[timeframe][1]
    first = previous + timedelta(seconds=seconds)
    if first >= current:
        return False
    step = timedelta(seconds=min(seconds, SAMPLE_EVERY))
    at, samples = first, 0
    while at < current:
        if order_flow.in_session(sym.sessions_json, at.astimezone(UTC)):
            return True
        at += step
        samples += 1
        if samples > SAMPLE_MAX:
            return True
    return False


def window(
    db: Session,
    row: Mt5Connection,
    sym: Mt5Symbol,
    timeframe: str,
    end: datetime,
    count: int,
) -> list[Candle]:
    """The latest `count` stored bars up to and including `end`, ascending."""
    return history.candle_rows(
        db, row, symbol=sym, timeframe=timeframe, start=None, end=end, limit=count
    )
