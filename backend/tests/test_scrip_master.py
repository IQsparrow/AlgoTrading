"""Scrip master parser and importer (D54, D63): lot history starts at capture, reruns are no-ops,
and conflicting or out-of-order files are refused before anything is written."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import Instrument, InstrumentLotSize, InstrumentMasterSnapshot
from app.fno.catalog import lot_on
from app.fno.lots import LotSizeError
from app.fno.scrip_master import import_scrip_master, parse_scrip_master

FIXTURE = Path(__file__).parent / "fixtures" / "fno" / "scrip_master_sample.csv"


def _text() -> str:
    return FIXTURE.read_text(encoding="utf-8")


def _nifty_lot_rows(db: Session) -> list[InstrumentLotSize]:
    return list(
        db.scalars(
            select(InstrumentLotSize).where(
                InstrumentLotSize.underlying_symbol == "NIFTY",
                InstrumentLotSize.source == "SCRIP_MASTER",
            )
        ).all()
    )


def _contract_id(db: Session, symbol: str) -> str:
    return db.scalar(select(Instrument.id).where(Instrument.symbol == symbol))


def test_parse_keeps_derivatives_under_canonical_symbols():
    parsed = parse_scrip_master(_text() + "NSE,1000,1,RELIANCE,RELIANCE-EQ,EQ,,0,\n")
    assert parsed.ignored == 1 and parsed.rejected == 0 and parsed.kind == "nfo_index"
    assert {r.symbol for r in parsed.rows} == {
        "NIFTY-FUT-2026-11-26",
        "NIFTY-OPT-2026-11-26-24000-CE",
        "NIFTY-OPT-2026-11-26-24000-PE",
    }
    fut = next(r for r in parsed.rows if r.kind == "FUT")
    assert fut.lot_size == 50 and fut.strike is None and fut.token == "35001"


def test_unknown_layout_is_refused():
    with pytest.raises(ValidationError) as exc:
        parse_scrip_master("tradingsymbol,lot_size\nNIFTY26NOVFUT,50\n", "odd.csv")
    assert "Token" in exc.value.details["missing"]
    assert exc.value.details["found"] == ["tradingsymbol", "lot_size"]


def test_first_import_starts_lot_history_at_the_capture_date(db: Session):
    report = import_scrip_master(db, parse_scrip_master(_text()), date(2026, 11, 26))
    db.commit()
    assert report.contracts_created == 3
    assert report.lot_rows_written == 3 and report.snapshot == "created"
    fut = _contract_id(db, "NIFTY-FUT-2026-11-26")
    lots = [
        (r.effective_from, r.lot_size)
        for r in _nifty_lot_rows(db)
        if r.instrument_id == fut
    ]
    assert lots == [(date(2026, 11, 26), 50)]
    assert lot_on(db, "NIFTY", date(2026, 11, 26), fut) == 50
    with pytest.raises(LotSizeError):
        lot_on(db, "NIFTY", date(2026, 11, 25), fut)


def test_rerunning_the_same_snapshot_changes_nothing(db: Session):
    import_scrip_master(db, parse_scrip_master(_text()), date(2026, 11, 26))
    db.commit()
    again = import_scrip_master(db, parse_scrip_master(_text()), date(2026, 11, 26))
    db.commit()
    assert again.contracts_created == 0 and again.contracts_updated == 0
    assert again.lot_rows_written == 0 and again.snapshot == "unchanged"
    assert len(_nifty_lot_rows(db)) == 3


def test_a_lot_change_is_dated_at_the_later_snapshot(db: Session):
    import_scrip_master(db, parse_scrip_master(_text()), date(2026, 11, 26))
    db.commit()
    changed = _text().replace(",50,", ",75,")
    report = import_scrip_master(db, parse_scrip_master(changed), date(2026, 12, 3))
    db.commit()
    assert report.lot_rows_written == 3 and report.contracts_updated == 3
    fut = _contract_id(db, "NIFTY-FUT-2026-11-26")
    assert lot_on(db, "NIFTY", date(2026, 12, 2), fut) == 50
    assert lot_on(db, "NIFTY", date(2026, 12, 3), fut) == 75
    snapshot = db.scalar(select(InstrumentMasterSnapshot).where(
        InstrumentMasterSnapshot.snapshot_date == date(2026, 12, 3)
    ))
    assert snapshot is not None and snapshot.row_count == 3


def test_near_and_far_expiries_can_carry_different_lots(db: Session):
    text = _text() + "NFO,35004,75,NIFTY,NIFTY31DECFUT,FUTIDX,31-DEC-2026,-0.01,XX\n"
    report = import_scrip_master(db, parse_scrip_master(text), date(2026, 11, 26))
    db.commit()
    assert report.lot_rows_written == 4  # near FUT, CE and PE at 50; far FUT at 75
    near = db.scalar(select(Instrument.id).where(Instrument.symbol == "NIFTY-FUT-2026-11-26"))
    far = db.scalar(select(Instrument.id).where(Instrument.symbol == "NIFTY-FUT-2026-12-31"))
    assert lot_on(db, "NIFTY", date(2026, 11, 26), near) == 50
    assert lot_on(db, "NIFTY", date(2026, 11, 26), far) == 75
    # A contract with no row of its own is refused, not priced from another expiry.
    with pytest.raises(LotSizeError):
        lot_on(db, "NIFTY", date(2026, 11, 26), "not-a-contract")


def test_a_snapshot_older_than_the_lot_history_is_refused(db: Session):
    import_scrip_master(db, parse_scrip_master(_text()), date(2026, 12, 3))
    db.commit()
    with pytest.raises(ValidationError):
        import_scrip_master(db, parse_scrip_master(_text()), date(2026, 11, 26))
