"""A lot-size history gap must refuse the backtest (BacktestRefused -> 4xx), never raise a raw
LotSizeError (500). Found in the browser walk: a NIFTY FUT continuous run dated before the first
lot row (effective 2026-11-26) crashed the API."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.backtest.service import BacktestRefused
from app.db.models import InstrumentLotSize
from app.fno.synthetic import LOT_SOURCE


def test_lot_size_gap_refuses_instead_of_crashing(db: Session):
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2026, 11, 26),
            lot_size=50,
            source=LOT_SOURCE,
        )
    )
    db.commit()

    lot_for = backtest_service._lot_on_or_refuse(db, "NIFTY")

    with pytest.raises(BacktestRefused, match="no lot size effective on 2026-11-13"):
        lot_for(date(2026, 11, 13), "")
    assert lot_for(date(2026, 11, 26), "") == 50
