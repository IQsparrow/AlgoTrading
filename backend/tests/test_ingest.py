"""Ingest pipeline + DB constraint tests (SQLite in-memory)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.time import IST
from app.data.adapters.csv_adapter import CSVAdapter
from app.data.sample import synthetic_bars, write_csv
from app.data.service import run_ingestion
from app.db.models import Candle, Instrument

HEADER = "timestamp,open,high,low,close,volume\n"


def _utc(y: int, mo: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return IST.localize(datetime(y, mo, d, h, mi)).astimezone(timezone.utc)


def _count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Candle))


def test_ingest_writes_candles_and_rerun_is_idempotent(db, instrument, csv_dir):
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), 5))
    adapter = CSVAdapter(csv_dir)
    start, end = _utc(2025, 11, 1), _utc(2026, 1, 1)

    first = run_ingestion(db, adapter, instrument, "1d", start, end)
    assert first.status == "SUCCEEDED"
    assert first.rows_ingested == 5
    assert _count(db) == 5

    second = run_ingestion(db, adapter, instrument, "1d", start, end)
    assert second.status == "SUCCEEDED"
    assert second.rows_ingested == 0
    assert second.quality_report_json["rows_already_present"] == 5
    assert _count(db) == 5


def test_window_filters_bars_and_reports_out_of_window(db, instrument, csv_dir):
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), 5))
    # Window covers 25th and 26th only (IST days).
    job = run_ingestion(
        db,
        CSVAdapter(csv_dir),
        instrument,
        "1d",
        _utc(2025, 11, 25),
        _utc(2025, 11, 26, 23, 59),
    )
    assert job.status == "SUCCEEDED"
    assert job.rows_ingested == 2
    assert job.quality_report_json["rows_out_of_window"] == 3


def test_bad_rows_are_counted_in_quality_report(db, instrument, csv_dir):
    text = (
        HEADER
        + "2025-11-24T09:15:00+05:30,100,101,99,100,1000\n"  # good
        + "2025-11-24T09:15:00+05:30,100,101,99,100,1000\n"  # duplicate
        + "2025-11-24T09:30:00+05:30,100,98,99,100,1000\n"  # high < low
        + "2025-11-24T09:45:00+05:30,oops,101,99,100,1000\n"  # unparseable
    )
    (csv_dir / "TESTSYM_15m.csv").write_text(text, encoding="utf-8")
    job = run_ingestion(
        db, CSVAdapter(csv_dir), instrument, "15m", _utc(2025, 11, 24), _utc(2025, 11, 25)
    )
    report = job.quality_report_json
    assert job.status == "SUCCEEDED"
    assert job.rows_ingested == 1
    assert report["duplicates_dropped"] == 1
    assert report["invalid_ohlc_dropped"] == 1
    assert report["rows_rejected_parse"] == 1


def test_missing_csv_records_failed_job(db, instrument, csv_dir):
    job = run_ingestion(
        db, CSVAdapter(csv_dir), instrument, "15m", _utc(2025, 11, 24), _utc(2025, 11, 25)
    )
    assert job.status == "FAILED"
    assert job.rows_ingested == 0
    assert "no CSV data" in job.error
    assert _count(db) == 0


def test_unique_constraint_blocks_duplicate_bars(db, instrument: Instrument):
    ts = datetime(2025, 11, 24, 3, 45, tzinfo=timezone.utc)
    values = dict(
        instrument_id=instrument.id,
        timeframe="15m",
        ts_utc=ts,
        open=Decimal("1"),
        high=Decimal("1"),
        low=Decimal("1"),
        close=Decimal("1"),
        volume=Decimal("1"),
    )
    db.add(Candle(**values))
    db.commit()
    db.add(Candle(**values))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
