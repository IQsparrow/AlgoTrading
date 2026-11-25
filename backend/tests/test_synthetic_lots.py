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


def test_legacy_provisioning_rows_are_replaced_by_the_synthetic_series(db: Session):
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2026, 11, 26),
            lot_size=50,
            source="synthetic",
        )
    )
    db.commit()

    upsert_synthetic_contracts(db, as_of=date(2026, 11, 26))
    db.commit()

    assert {r.source for r in _nifty_lots(db)} == {LOT_SOURCE}


def test_real_lot_rows_are_never_mixed_into_the_synthetic_series(db: Session):
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2020, 1, 1),
            lot_size=25,
            source="NSE_CIRCULAR",
        )
    )
    db.commit()
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 26))
    db.commit()
    first_day = first_synthetic_session(now_utc())

    # The real 2020 row is ignored: the synthetic series has no history before its first session.
    with pytest.raises(LotSizeError):
        lot_on(db, "NIFTY", date(2021, 1, 1))
    assert lot_on(db, "NIFTY", first_day) == 50
    # The real row is untouched.
    real = db.scalars(
        select(InstrumentLotSize).where(InstrumentLotSize.source == "NSE_CIRCULAR")
    ).one()
    assert real.lot_size == 25
