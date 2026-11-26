"""Real live data storage (D82, D63). Real contracts and the live index only.

Writes refuse any instrument whose `data_source` is not a live-real source, so synthetic and real
bars never share a series. Higher timeframes are rebuilt only from completed buckets, so a bar
that is still forming can never reach the engine.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc
from app.data.aggregate import aggregate, bucket_start, interval
from app.data.types import RawBar
from app.db.models import Candle, Instrument, LiveQuoteSnapshot
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.live.bars import MINUTE, ClosedMinute, is_session_minute

WRITABLE_SOURCES = frozenset({SCRIP_MASTER_SOURCE, REAL_LIVE_SOURCE})
HIGHER_TIMEFRAMES = ("3m", "5m", "15m", "30m", "60m")
FLAG_GAP = "GAP"
FLAG_CARRY = "CARRY"


def has_session_minute_between(earlier: datetime, later: datetime) -> bool:
    cursor = earlier + MINUTE
    while cursor < later:
        if is_session_minute(cursor):
            return True
        cursor += MINUTE
    return False


def write_live_minutes(db: Session, instrument: Instrument, minutes: Iterable[ClosedMinute]) -> int:
    """Upsert final 1m bars, their quote snapshots, and completed higher-timeframe bars."""
    if instrument.data_source not in WRITABLE_SOURCES:
        raise ValueError(
            f"{instrument.symbol} is not a real live instrument; live bars are not written (D63)"
        )
    ordered = sorted({m.ts_utc: m for m in minutes}.values(), key=lambda m: m.ts_utc)
    if not ordered:
        return 0
    previous = db.scalar(
        select(Candle)
        .where(
            Candle.instrument_id == instrument.id,
            Candle.timeframe == "1m",
            Candle.ts_utc < ordered[0].ts_utc,
        )
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )
    prior = as_utc(previous.ts_utc) if previous is not None else None
    for minute in ordered:
        gap = prior is not None and has_session_minute_between(prior, minute.ts_utc)
        flags = [FLAG_CARRY] if minute.carried else []
        if gap:
            flags.append(FLAG_GAP)
        _upsert_candle(db, instrument.id, "1m", minute, ",".join(flags))
        _upsert_snapshot(db, instrument.id, minute)
        prior = minute.ts_utc
    db.flush()  # the rebuild reads these rows; the session does not autoflush
    _rebuild_higher(db, instrument.id, ordered)
    db.commit()
    return len(ordered)


def _upsert_candle(
    db: Session, instrument_id: str, timeframe: str, minute: ClosedMinute, flags: str
) -> None:
    row = db.scalar(
        select(Candle).where(
            Candle.instrument_id == instrument_id,
            Candle.timeframe == timeframe,
            Candle.ts_utc == minute.ts_utc,
        )
    )
    if row is None:
        row = Candle(
            instrument_id=instrument_id,
            timeframe=timeframe,
            ts_utc=minute.ts_utc,
            quality_flags=flags,
        )
        db.add(row)
    row.open = minute.open
    row.high = minute.high
    row.low = minute.low
    row.close = minute.close
    row.volume = minute.volume
    row.quality_flags = flags


def _upsert_snapshot(db: Session, instrument_id: str, minute: ClosedMinute) -> None:
    row = db.scalar(
        select(LiveQuoteSnapshot).where(
            LiveQuoteSnapshot.instrument_id == instrument_id,
            LiveQuoteSnapshot.ts_utc == minute.ts_utc,
        )
    )
    if row is None:
        row = LiveQuoteSnapshot(instrument_id=instrument_id, ts_utc=minute.ts_utc)
        db.add(row)
    row.bid = minute.bid
    row.ask = minute.ask
    row.ltp = minute.close
    row.quote_at_utc = minute.quote_at


def _rebuild_higher(db: Session, instrument_id: str, minutes: list[ClosedMinute]) -> None:
    closed_upto = max(m.ts_utc for m in minutes) + MINUTE
    for timeframe in HIGHER_TIMEFRAMES:
        starts = {bucket_start(m.ts_utc, timeframe) for m in minutes}
        low = min(starts)
        high = max(starts) + interval(timeframe)
        rows = list(
            db.scalars(
                select(Candle)
                .where(
                    Candle.instrument_id == instrument_id,
                    Candle.timeframe == "1m",
                    Candle.ts_utc >= low,
                    Candle.ts_utc < high,
                )
                .order_by(Candle.ts_utc.asc())
            ).all()
        )
        flags: dict[datetime, set[str]] = {}
        raw: list[RawBar] = []
        for row in rows:
            ts = as_utc(row.ts_utc)
            raw.append(
                RawBar(
                    ts_utc=ts,
                    open=row.open,
                    high=row.high,
                    low=row.low,
                    close=row.close,
                    volume=row.volume,
                )
            )
            bucket = bucket_start(ts, timeframe)
            flags.setdefault(bucket, set()).update(
                f for f in (row.quality_flags or "").split(",") if f
            )
        for bar in aggregate(raw, timeframe):
            if bar.ts_utc + interval(timeframe) > closed_upto:
                continue  # still forming
            _upsert_bar(
                db,
                instrument_id,
                timeframe,
                bar.ts_utc,
                bar.open,
                bar.high,
                bar.low,
                bar.close,
                bar.volume,
                ",".join(sorted(flags.get(bar.ts_utc, set()))),
            )


def _upsert_bar(
    db: Session,
    instrument_id: str,
    timeframe: str,
    ts: datetime,
    open_: Decimal,
    high: Decimal,
    low: Decimal,
    close: Decimal,
    volume: Decimal,
    flags: str,
) -> None:
    row = db.scalar(
        select(Candle).where(
            Candle.instrument_id == instrument_id,
            Candle.timeframe == timeframe,
            Candle.ts_utc == ts,
        )
    )
    if row is None:
        row = Candle(instrument_id=instrument_id, timeframe=timeframe, ts_utc=ts)
        db.add(row)
    row.open = open_
    row.high = high
    row.low = low
    row.close = close
    row.volume = volume
    row.quality_flags = flags
