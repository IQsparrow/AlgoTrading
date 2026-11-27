"""Ingest pipeline: adapter -> window filter -> validation -> idempotent candle insert -> job
record."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.time import as_utc
from app.data.adapters.base import DataAdapter
from app.data.quality import QualityReport, validate_bars
from app.data.timeframes import Timeframe
from app.data.types import RawBar
from app.db.models import Candle, IngestionJob, Instrument
from app.fno.real_contracts import mixing_refusal
from app.fx.data import fx_refusal
from app.fx.pairs import is_fx


def run_ingestion(
    db: Session,
    adapter: DataAdapter,
    instrument: Instrument,
    timeframe: Timeframe,
    from_ts: datetime,
    to_ts: datetime,
) -> IngestionJob:
    """Ingest bars in [from_ts, to_ts]. Existing bars are kept (idempotent re-runs)."""
    start, end = as_utc(from_ts), as_utc(to_ts)
    base = dict(
        source=adapter.name,
        instrument_id=instrument.id,
        timeframe=timeframe,
        from_ts=start,
        to_ts=end,
    )
    fx = is_fx(instrument)
    refusal = fx_refusal(instrument, adapter.name) or mixing_refusal(instrument, adapter.name)
    if refusal:
        return _record_failure(db, base, refusal)
    try:
        result = adapter.fetch(
            symbol=instrument.symbol, exchange=instrument.exchange, timeframe=timeframe
        )
        in_window = [b for b in result.bars if start <= b.ts_utc <= end]
        clean, report = validate_bars(in_window, timeframe, "FX" if fx else "IN")
        report.rows_rejected_parse = result.rejected_rows
        report.rows_out_of_window = len(result.bars) - len(in_window)

        inserted = _insert_new(db, instrument.id, timeframe, clean, report)
        if fx and inserted and not instrument.data_source:
            instrument.data_source = adapter.name  # one source per Forex series
        job = IngestionJob(
            **base,
            status="SUCCEEDED",
            rows_ingested=inserted,
            quality_report_json=report.to_dict(),
        )
        db.add(job)
        db.commit()
        return job
    except AppError as exc:
        db.rollback()
        return _record_failure(db, base, str(exc.message))
    except IntegrityError as exc:  # concurrent ingest hit the UNIQUE(instrument, tf, ts) guard
        db.rollback()
        return _record_failure(db, base, f"duplicate bars detected: {exc.orig}")


def _insert_new(
    db: Session,
    instrument_id: str,
    timeframe: str,
    bars: list[RawBar],
    report: QualityReport,
) -> int:
    if not bars:
        return 0
    lo, hi = bars[0].ts_utc, bars[-1].ts_utc
    existing = {
        as_utc(ts)
        for ts in db.scalars(
            select(Candle.ts_utc).where(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == timeframe,
                Candle.ts_utc >= lo,
                Candle.ts_utc <= hi,
            )
        )
    }
    new_rows = [
        Candle(
            instrument_id=instrument_id,
            timeframe=timeframe,
            ts_utc=b.ts_utc,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
            open_interest=b.open_interest,
            spread=b.spread,
            quality_flags=",".join(b.flags),
        )
        for b in bars
        if b.ts_utc not in existing
    ]
    report.rows_already_present = len(bars) - len(new_rows)
    db.add_all(new_rows)
    db.flush()
    return len(new_rows)


def _record_failure(db: Session, base: dict[str, Any], message: str) -> IngestionJob:
    job = IngestionJob(**base, status="FAILED", rows_ingested=0, error=message[:500])
    db.add(job)
    db.commit()
    return job
