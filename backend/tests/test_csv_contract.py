"""CSV contract column (D62): one file can hold several contracts, each read by name only."""

from __future__ import annotations

import io
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.errors import NotFoundError, ValidationError
from app.data.adapters.csv_adapter import CSVAdapter, parse_csv

TWO_CONTRACTS = (
    "contract,timestamp,open,high,low,close,volume\n"
    "NIFTY-FUT-2026-11-19,2026-11-19T09:15:00,100,101,99,100.5,10\n"
    "NIFTY-FUT-2026-12-31,2026-11-19T09:15:00,200,201,199,200.5,20\n"
)


def test_the_contract_column_selects_one_contract():
    result = parse_csv(io.StringIO(TWO_CONTRACTS), contract="NIFTY-FUT-2026-11-19")
    assert len(result.bars) == 1
    assert result.bars[0].close == Decimal("100.5")


def test_a_file_with_a_contract_column_must_name_one_contract():
    with pytest.raises(ValidationError):
        parse_csv(io.StringIO(TWO_CONTRACTS))


def test_a_contract_absent_from_the_file_is_not_found():
    with pytest.raises(NotFoundError):
        parse_csv(io.StringIO(TWO_CONTRACTS), contract="NIFTY-FUT-2030-01-01")


def test_a_contract_symbol_falls_back_to_the_underlying_file(tmp_path: Path):
    (tmp_path / "NIFTY_5m.csv").write_text(TWO_CONTRACTS, encoding="utf-8")
    result = CSVAdapter(tmp_path).fetch(
        symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="5m"
    )
    assert len(result.bars) == 1
