"""SYNTHETIC lot-size series (D60): one series per underlying, starting at the first synthetic
session, never mixed with real rows (D17), and fail-closed when no row is effective (D55)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.data.synthetic import first_synthetic_session
from app.db.models import InstrumentLotSize
from app.fno.catalog import lot_on, upsert_synthetic_contracts
from app.fno.lots import LotSizeError
from app.fno.synthetic import LOT_SOURCE


def _nifty_lots(db: Session) -> list[InstrumentLotSize]:
    return list(
        db.scalars(
            select(InstrumentLotSize).where(
                InstrumentLotSize.underlying_symbol == "NIFTY",
                InstrumentLotSize.instrument_id == "",
            )
        ).all()
    )


def test_series_starts_at_the_first_synthetic_session_and_is_not_moved_by_later_runs(db: Session):
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 26))
    db.commit()
    first_day = first_synthetic_session(now_utc())

    rows = _nifty_lots(db)
    assert [(r.source, r.effective_from) for r in rows] == [(LOT_SOURCE, first_day)]
    assert lot_on(db, "NIFTY", first_day) == 50

    # A later provisioning run must not push the start forward.
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 27))
    db.commit()
    assert [r.effective_from for r in _nifty_lots(db)] == [first_day]


def test_before_the_first_session_the_lookup_refuses_instead_of_guessing(db: Session):
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 26))
    db.commit()
    first_day = first_synthetic_session(now_utc())

    with pytest.raises(LotSizeError):
        lot_on(db, "NIFTY", first_day - timedelta(days=1))


def test_real_lot_history_replaces_the_synthetic_series_for_that_underlying(db: Session):
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2020, 1, 1),
            lot_size=25,
            source="SCRIP_MASTER",
        )
    )
    db.commit()
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 26))
    db.commit()
    first_day = first_synthetic_session(now_utc())

    # One source per underlying (D63): the real series answers every date; synthetic rows are kept
    # but not read.
    assert lot_on(db, "NIFTY", date(2021, 1, 1)) == 25
    assert lot_on(db, "NIFTY", first_day) == 25
    synthetic = db.scalars(
        select(InstrumentLotSize).where(
            InstrumentLotSize.underlying_symbol == "NIFTY",
            InstrumentLotSize.source == "SYNTHETIC",
        )
    ).all()
    assert len(synthetic) == 1
