"""Unit tests for the CSV adapter (parsing, IST handling, error paths)."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.core.errors import NotFoundError, ValidationError
from app.data.adapters.csv_adapter import CSVAdapter, parse_csv

HEADER = "timestamp,open,high,low,close,volume\n"


def test_naive_timestamps_are_read_as_ist():
    text = HEADER + "2025-11-24T09:15:00,100,101,99,100.5,1000\n"
    result = parse_csv(io.StringIO(text))
    bar = result.bars[0]
    assert bar.ts_utc == datetime(2025, 11, 24, 3, 45, tzinfo=timezone.utc)
    assert bar.close == Decimal("100.5")
    assert bar.open_interest is None


def test_explicit_offset_is_respected():
    text = HEADER + "2025-11-24T09:15:00+05:30,100,101,99,100,1000\n"
    bar = parse_csv(io.StringIO(text)).bars[0]
    assert bar.ts_utc == datetime(2025, 11, 24, 3, 45, tzinfo=timezone.utc)


def test_headers_are_case_insensitive_and_open_interest_is_optional():
    text = (
        "Timestamp,Open,High,Low,Close,Volume,Open_Interest\n"
        "2025-11-24T09:15:00+05:30,100,101,99,100,1000,5000\n"
    )
    bar = parse_csv(io.StringIO(text)).bars[0]
    assert bar.open_interest == Decimal("5000")


def test_bad_rows_are_counted_not_fatal():
    text = (
        HEADER
        + "2025-11-24T09:15:00+05:30,100,101,99,100,1000\n"
        + "not-a-date,100,101,99,100,1000\n"
        + "2025-11-24T09:30:00+05:30,oops,101,99,100,1000\n"
    )
    result = parse_csv(io.StringIO(text))
    assert len(result.bars) == 1
    assert result.rejected_rows == 2


def test_missing_required_column_is_rejected():
    text = "timestamp,open,high,low,close\n2025-11-24T09:15:00,1,1,1,1\n"
    with pytest.raises(ValidationError) as exc:
        parse_csv(io.StringIO(text))
    assert exc.value.details == {"missing": ["volume"]}


def test_missing_file_raises_not_found(tmp_path):
    with pytest.raises(NotFoundError):
        CSVAdapter(tmp_path).fetch(symbol="NOPE", exchange="NSE", timeframe="1d")


def test_path_traversal_symbol_is_rejected(tmp_path):
    with pytest.raises(ValidationError):
        CSVAdapter(tmp_path).path_for("../etc/passwd", "1d")


def test_symbol_with_space_maps_to_underscore_filename(tmp_path):
    path = CSVAdapter(tmp_path).path_for("NIFTY 50", "1d")
    assert path.name == "NIFTY_50_1d.csv"
