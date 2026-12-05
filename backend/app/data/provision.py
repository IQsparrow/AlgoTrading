"""Ensure an instrument has market data. The first request for an instrument with no candles
provisions
synthetic history for every timeframe. Instruments that already have candles (CSV or synthetic) are
never touched.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.service import run_ingestion
from app.data.synthetic import SyntheticAdapter
from app.data.timeframes import INTERVAL_SECONDS, Timeframe
from app.db.models import Candle, Instrument
from app.fno.feed import FutureSyntheticAdapter
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE, is_real_fno
from app.fno.synthetic import ContractSpec
from app.fx.data import FxSyntheticAdapter
from app.fx.pairs import is_fx
from app.mt5 import MT5_SOURCE

WINDOW_START = datetime(2000, 1, 1, tzinfo=UTC)
WINDOW_END = datetime(2100, 1, 1, tzinfo=UTC)


def has_candles(db: Session, instrument_id: str) -> bool:
    found = db.scalar(select(Candle.id).where(Candle.instrument_id == instrument_id).limit(1))
    return found is not None


def synthetic_adapter(
    instrument: Instrument, now: datetime
) -> SyntheticAdapter | FutureSyntheticAdapter | FxSyntheticAdapter:
    """The synthetic adapter that generates this instrument's history."""
    if is_fx(instrument):
        return FxSyntheticAdapter(now)
    expiry = instrument.expiry_date
    if instrument.segment == "FUT" and expiry is not None and instrument.underlying_symbol:
        return FutureSyntheticAdapter(
            ContractSpec(
                symbol=instrument.symbol,
                underlying=instrument.underlying_symbol,
                expiry=expiry,
                series="monthly" if "-FUT-M-" in instrument.symbol else "weekly",
                lot_size=instrument.lot_size,
                tick_size=instrument.tick_size,
            ),
            now,
        )
    return SyntheticAdapter(now)


def provision_synthetic(db: Session, instrument: Instrument, now: datetime) -> None:
    """Ingest synthetic history for every timeframe. Does not check for existing candles; callers
    decide (see ensure_market_data and scripts/regen_synthetic.py)."""
    adapter = synthetic_adapter(instrument, now)
    for timeframe in INTERVAL_SECONDS:
        run_ingestion(
            db, adapter, instrument, cast(Timeframe, timeframe), WINDOW_START, WINDOW_END
        )  # keys of INTERVAL_SECONDS are the Timeframe literals


def ensure_market_data(db: Session, instrument: Instrument, now: datetime) -> bool:
    """Provision synthetic history for all timeframes if the instrument has no candles.

    Returns True when provisioning ran. Safe to call on every request (cheap check when data
    exists).
    """
    # Real F&O contracts, the live index and broker (MT5) bars never receive synthetic history
    # (D63, D82, D113).
    if (
        is_real_fno(instrument)
        or instrument.data_source in (SCRIP_MASTER_SOURCE, REAL_LIVE_SOURCE, MT5_SOURCE)
        or has_candles(db, instrument.id)
    ):
        return False
    provision_synthetic(db, instrument, now)
    return True
