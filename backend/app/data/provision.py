"""Ensure an instrument has market data. The first request for an instrument with no candles provisions
synthetic history for every timeframe. Instruments that already have candles (CSV or synthetic) are never touched.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.service import run_ingestion
from app.data.synthetic import SyntheticAdapter
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import Candle, Instrument
from app.fno.feed import FutureSyntheticAdapter
from app.fno.synthetic import ContractSpec

WINDOW_START = datetime(2000, 1, 1, tzinfo=timezone.utc)
WINDOW_END = datetime(2100, 1, 1, tzinfo=timezone.utc)


def has_candles(db: Session, instrument_id: str) -> bool:
    return db.scalar(select(Candle.id).where(Candle.instrument_id == instrument_id).limit(1)) is not None


def ensure_market_data(db: Session, instrument: Instrument, now: datetime) -> bool:
    """Provision synthetic history for all timeframes if the instrument has no candles.

    Returns True when provisioning ran. Safe to call on every request (cheap check when data exists).
    """
    if has_candles(db, instrument.id):
        return False
    adapter: SyntheticAdapter | FutureSyntheticAdapter
    if instrument.segment == "FUT" and instrument.expiry_date is not None and instrument.underlying_symbol:
        adapter = FutureSyntheticAdapter(
            ContractSpec(
                symbol=instrument.symbol,
                underlying=instrument.underlying_symbol,
                expiry=instrument.expiry_date,
                series="monthly" if "-FUT-M-" in instrument.symbol else "weekly",
                lot_size=instrument.lot_size,
                tick_size=instrument.tick_size,
            ),
            now,
        )
    else:
        adapter = SyntheticAdapter(now)
    for timeframe in INTERVAL_SECONDS:
        run_ingestion(db, adapter, instrument, timeframe, WINDOW_START, WINDOW_END)
    return True
