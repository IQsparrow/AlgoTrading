"""Contract allowlist and live index for the live feed (docs/20 section 4, D80, D82).

Scrip-master contracts are stored with exchange NSE (the importer's convention). Flattrade's
derivative exchange is NFO, so the feed maps by segment, not by the stored exchange.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import Instrument
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.fno.scrip_master import ScripImport, import_scrip_master, parse_scrip_master

LIVE_INDEX_TOKENS: Final = {"NIFTY": "26000", "BANKNIFTY": "26009"}  # docs/20 section 2.5 examples
SCRIP_MASTER_NAME: Final = "NFO scrip master"


def nse_venue(instrument: Instrument) -> str:
    """Exchange code used on the wire by Indian brokers: derivatives trade on NFO."""
    return "NFO" if instrument.segment in ("FUT", "OPT") else instrument.exchange


def is_listed_today(instrument: Instrument, today: date) -> bool:
    return (
        instrument.segment in ("FUT", "OPT")
        and instrument.data_source == SCRIP_MASTER_SOURCE
        and instrument.active
        and instrument.expiry_date is not None
        and instrument.expiry_date >= today
    )


def require_listed(instrument: Instrument, today: date) -> None:
    if not is_listed_today(instrument, today):
        raise ValidationError(
            f"{instrument.symbol} is not a live contract in today's scrip master; "
            "refresh the master first (docs/20)",
            details={"instrument_id": instrument.id},
        )


def refresh_scrip_master(db: Session, text: str, snapshot_date: date) -> ScripImport:
    """Import the day's NFO master (lot size, expiry, token) and commit it."""
    parsed = parse_scrip_master(text, SCRIP_MASTER_NAME)
    report = import_scrip_master(db, parsed, snapshot_date)
    db.commit()
    return report


def live_index_instrument(db: Session, underlying: str) -> Instrument:
    token = LIVE_INDEX_TOKENS.get(underlying)
    if token is None:
        raise ValidationError(f"no live index token for {underlying}")
    symbol = f"{underlying}-LIVE"
    row = db.scalar(
        select(Instrument).where(
            Instrument.symbol == symbol, Instrument.data_source == REAL_LIVE_SOURCE
        )
    )
    if row is None:
        row = Instrument(
            symbol=symbol,
            exchange="NSE",
            segment="IDX",
            name=f"{underlying} live index (Flattrade ticks)",
            lot_size=1,
            tick_size=Decimal("0.05"),
            instrument_token=token,
            underlying_symbol=underlying,
            data_source=REAL_LIVE_SOURCE,
            active=True,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row
