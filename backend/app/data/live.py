"""Live feed: extends the synthetic 1m series in real time and keeps every timeframe in step.

- The forming minute is recomputed from the prior stored close, so repeated polls are idempotent and
  the
  bar is final once its minute has closed (same prefix-consistent path as the history generator).
- Only NSE session minutes (09:15-15:29 IST on trading days) are written. Weekends and holidays are
  skipped.
- Higher timeframes are rebuilt from the stored 1m bars, so all timeframes always agree.
- Never writes bars after `now`.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.sessions import SESSION_OPEN, is_trading_day
from app.core.time import IST, as_utc, to_ist
from app.data.aggregate import aggregate, bucket_start, interval
from app.data.synthetic import LAST_SESSION_MINUTE, STEP_SECONDS, STEPS_PER_MINUTE, minute_path
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import RawBar
from app.db.models import Candle, Instrument

MINUTE = timedelta(minutes=1)
MAX_MINUTES_PER_CALL = 400  # a full session is 375 minutes
_LOCK = threading.Lock()


def is_session_minute(ts: datetime) -> bool:
    ist = to_ist(ts)
    return is_trading_day(ist.date()) and SESSION_OPEN <= ist.time() <= LAST_SESSION_MINUTE


def next_session_minute(ts: datetime) -> datetime:
    """First session minute (UTC) at or after `ts`, floored to the minute."""
    cursor = as_utc(ts).replace(second=0, microsecond=0)
    for _ in range(30):  # enough for any weekend or holiday run
        ist = to_ist(cursor)
        if is_trading_day(ist.date()) and ist.time() <= LAST_SESSION_MINUTE:
            if ist.time() < SESSION_OPEN:
                return IST.localize(datetime.combine(ist.date(), SESSION_OPEN)).astimezone(UTC)
            return cursor
        next_day = ist.date() + timedelta(days=1)
        cursor = IST.localize(datetime.combine(next_day, SESSION_OPEN)).astimezone(UTC)
    raise RuntimeError("no trading session found")


def advance_live(db: Session, instrument: Instrument, now: datetime) -> int:
    """Write the forming and newly closed 1m bars up to `now`, then rebuild affected higher
    timeframes.

    Returns the number of 1m bars written or updated. Calling it again for the same `now` changes
    nothing.
    """
    now = as_utc(now)
    current = now.replace(second=0, microsecond=0)
    with _LOCK:
        try:
            return _advance(db, instrument, now, current)
        except IntegrityError:
            db.rollback()  # a concurrent writer in another process got there first
            return 0


def _advance(db: Session, instrument: Instrument, now: datetime, current: datetime) -> int:
    last = _latest_1m(db, instrument.id)
    if last is None:
        return 0  # provisioning must run first

    last_ts = as_utc(last.ts_utc)
    if last_ts + MINUTE > now:
        # The last stored minute is still forming: recompute it from the bar before it.
        cursor = last_ts
        anchor = _prior_1m(db, instrument.id, last_ts)
        if anchor is None:
            return 0
    else:
        cursor = next_session_minute(last_ts + MINUTE)
        anchor = last
    prev_close = anchor.close

    touched: list[datetime] = []
    while cursor <= current and len(touched) < MAX_MINUTES_PER_CALL:
        if not is_session_minute(cursor):
            cursor = next_session_minute(cursor)
            continue
        elapsed = (now - cursor).total_seconds()
        steps = STEPS_PER_MINUTE if elapsed >= 60 else int(elapsed) // STEP_SECONDS
        bar = minute_path(instrument.symbol, cursor, prev_close, steps)
        _upsert(db, instrument.id, "1m", bar)
        prev_close = bar.close
        touched.append(cursor)
        cursor += MINUTE

    if not touched:
        return 0
    _rebuild_higher(db, instrument.id, touched)
    db.commit()
    return len(touched)


def _minute_rows(instrument_id: str) -> Select[Any]:
    return select(Candle).where(Candle.instrument_id == instrument_id, Candle.timeframe == "1m")


def _latest_1m(db: Session, instrument_id: str) -> Candle | None:
    row = db.scalar(_minute_rows(instrument_id).order_by(Candle.ts_utc.desc()).limit(1))
    return cast(Candle | None, row)  # the statement selects Candle entities


def _prior_1m(db: Session, instrument_id: str, before: datetime) -> Candle | None:
    stmt = (
        _minute_rows(instrument_id)
        .where(Candle.ts_utc < before)
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )
    return cast(Candle | None, db.scalar(stmt))  # the statement selects Candle entities


def _upsert(db: Session, instrument_id: str, timeframe: str, bar: RawBar) -> None:
    row = db.scalar(
        select(Candle).where(
            Candle.instrument_id == instrument_id,
            Candle.timeframe == timeframe,
            Candle.ts_utc == bar.ts_utc,
        )
    )
    if row is None:
        row = Candle(
            instrument_id=instrument_id,
            timeframe=timeframe,
            ts_utc=bar.ts_utc,
            quality_flags="",
        )
        db.add(row)
    row.open = bar.open
    row.high = bar.high
    row.low = bar.low
    row.close = bar.close
    row.volume = bar.volume
    row.open_interest = None
    db.flush()


def _to_raw(c: Candle) -> RawBar:
    return RawBar(
        ts_utc=as_utc(c.ts_utc),
        open=c.open,
        high=c.high,
        low=c.low,
        close=c.close,
        volume=c.volume,
    )


def _rebuild_higher(db: Session, instrument_id: str, minute_starts: list[datetime]) -> None:
    for timeframe in INTERVAL_SECONDS:
        if timeframe == "1m":
            continue
        for start in {bucket_start(m, timeframe) for m in minute_starts}:
            end = start + interval(timeframe)
            stmt = (
                _minute_rows(instrument_id)
                .where(Candle.ts_utc >= start, Candle.ts_utc < end)
                .order_by(Candle.ts_utc.asc())
            )
            minutes = db.scalars(stmt).all()
            if not minutes:
                continue
            bars = aggregate([_to_raw(m) for m in minutes], timeframe)
            _upsert(db, instrument_id, timeframe, bars[0])
