"""Bhavcopy parser, adapter and import (D54, D62). Fixtures follow the documented column names;
they are not NSE samples."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.data.adapters.bhavcopy import BhavcopyAdapter, import_bhavcopy, parse_bhavcopy
from app.data.provision import WINDOW_END, WINDOW_START
from app.db.models import Candle, Instrument

FIXTURES = Path(__file__).parent / "fixtures" / "fno"


def _sample() -> str:
    return (FIXTURES / "bhavcopy_udiff_sample.csv").read_text(encoding="utf-8")


def test_rows_map_to_canonical_contract_symbols():
    rows, rejected = parse_bhavcopy(_sample(), "sample.csv")
    assert rejected == 1  # only the XXX instrument-type row
    symbols = {r.symbol for r in rows}
    assert {
        "NIFTY-FUT-2026-11-19",
        "NIFTY-OPT-2026-11-19-24000-CE",
        "NIFTY-OPT-2026-11-19-24000-PE",
        "RELIANCE-FUT-2026-11-26",
    } <= symbols


def test_futures_carry_no_strike_and_bars_start_at_ist_midnight():
    rows, _ = parse_bhavcopy(_sample(), "sample.csv")
    fut = next(r for r in rows if r.symbol == "NIFTY-FUT-2026-11-19")
    assert fut.kind == "FUT" and fut.strike is None and fut.lot_size == 50
    assert fut.bar.ts_utc == datetime(2026, 11, 18, 18, 30, tzinfo=UTC)
    assert fut.bar.close == Decimal("23100.00")


def test_options_carry_strike_and_option_type():
    rows, _ = parse_bhavcopy(_sample(), "sample.csv")
    ce = next(r for r in rows if r.option_type == "CE")
    assert ce.kind == "OPT" and ce.strike == Decimal("24000")


def test_pipe_delimited_dat_is_read_with_the_same_names():
    text = (FIXTURES / "bhavcopy_pipe_sample.DAT").read_text(encoding="utf-8")
    rows, rejected = parse_bhavcopy(text, "FNO_BC20261120.DAT")
    assert rejected == 0 and len(rows) == 2


def test_unknown_layout_is_refused_and_names_the_missing_columns():
    text = "BizDt,TckrSymb,ClsPric\n2026-11-20,NIFTY,23100\n"
    with pytest.raises(ValidationError) as exc:
        parse_bhavcopy(text, "odd.csv")
    assert "FinInstrmTp" in exc.value.details["missing"]


def test_adapter_serves_daily_bars_per_contract_in_time_order(tmp_path: Path):
    (tmp_path / "udiff.csv").write_text(_sample(), encoding="utf-8")
    adapter = BhavcopyAdapter(tmp_path)
    result = adapter.fetch(symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="1d")
    assert [b.close for b in result.bars] == [Decimal("23100.00"), Decimal("23180.00")]


def test_adapter_is_daily_only_and_reports_unknown_contracts(tmp_path: Path):
    (tmp_path / "udiff.csv").write_text(_sample(), encoding="utf-8")
    adapter = BhavcopyAdapter(tmp_path)
    with pytest.raises(ValidationError):
        adapter.fetch(symbol="NIFTY-FUT-2026-11-19", exchange="NSE", timeframe="5m")
    with pytest.raises(NotFoundError):
        adapter.fetch(symbol="NIFTY-FUT-2030-01-01", exchange="NSE", timeframe="1d")


def test_missing_folder_is_an_empty_import(db: Session, tmp_path: Path):
    report = import_bhavcopy(
        db, tmp_path / "absent", window_start=WINDOW_START, window_end=WINDOW_END
    )
    assert report.files == 0 and report.contracts_created == 0


def test_import_creates_real_contracts_and_rerun_adds_nothing(db: Session, tmp_path: Path):
    (tmp_path / "udiff.csv").write_text(_sample(), encoding="utf-8")
    first = import_bhavcopy(db, tmp_path, window_start=WINDOW_START, window_end=WINDOW_END)
    assert first.contracts_created == 4
    assert first.contracts_ingested == 4
    assert first.bars_inserted == 5
    assert first.refused == []

    option = db.scalar(select(Instrument).where(Instrument.symbol.like("%-24000-CE")))
    assert option is not None and option.data_source == "nse_bhavcopy"
    assert option.segment == "OPT" and option.strike == Decimal("24000")

    second = import_bhavcopy(db, tmp_path, window_start=WINDOW_START, window_end=WINDOW_END)
    assert second.contracts_created == 0 and second.bars_inserted == 0


def test_import_refuses_a_lot_size_that_disagrees_with_the_instrument(
    db: Session, tmp_path: Path
):
    db.add(
        Instrument(
            symbol="NIFTY-FUT-2026-11-19",
            exchange="NSE",
            segment="FUT",
            name="NIFTY futures",
            lot_size=75,
            underlying_symbol="NIFTY",
            expiry_date=date(2026, 11, 19),
            data_source="scrip_master",
            active=True,
        )
    )
    db.commit()
    (tmp_path / "udiff.csv").write_text(_sample(), encoding="utf-8")

    report = import_bhavcopy(db, tmp_path, window_start=WINDOW_START, window_end=WINDOW_END)

    assert any(r.startswith("NIFTY-FUT-2026-11-19: file lot 50") for r in report.refused)
    written = db.scalars(
        select(Candle).join(Instrument).where(Instrument.symbol == "NIFTY-FUT-2026-11-19")
    ).all()
    assert written == []
