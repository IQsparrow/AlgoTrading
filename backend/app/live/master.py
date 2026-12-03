"""Contract allowlist and live index for the live feed (docs/20 section 4, D80, D82).

Scrip-master contracts are stored with exchange NSE or BSE (the importer's convention). The
derivative exchange on the wire is NFO or BFO, so the feed maps by segment and stored exchange.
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
from app.fno.underlyings import get_underlying, link_spots, sync_underlyings

SCRIP_MASTER_NAME: Final = "NFO scrip master"


def nse_venue(instrument: Instrument) -> str:
    """Exchange code used on the wire by Indian brokers: NSE derivatives trade on NFO, BSE ones
    on BFO."""
    if instrument.segment in ("FUT", "OPT"):
        return "BFO" if instrument.exchange == "BSE" else "NFO"
    return instrument.exchange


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
    """Import one derivatives file (lot size, expiry, token), then bring the underlyings table in
    line with it, and commit."""
    parsed = parse_scrip_master(text, SCRIP_MASTER_NAME)
    report = import_scrip_master(db, parsed, snapshot_date)
    sync_underlyings(db, parsed, snapshot_date)
    link_spots(db)
    db.commit()
    return report


def live_index_instrument(db: Session, underlying: str) -> Instrument:
    """The instrument that holds the live ticks of an underlying's spot. Its token comes from the
    underlying's spot instrument in the contract files; a name with no spot token has no live
    series, and the caller is told so instead of a guess being used."""
    entry = get_underlying(db, underlying)
    spot = (
        None
        if entry is None or entry.spot_instrument_id is None
        else db.get(Instrument, entry.spot_instrument_id)
    )
    token = None if spot is None else spot.instrument_token
    if spot is None or not token:
        raise ValidationError(
            f"no spot instrument with a broker token for {underlying}; "
            "refresh the contract files first",
            details={"underlying": underlying},
        )
    symbol = f"{underlying}-LIVE"
    row = db.scalar(
        select(Instrument).where(
            Instrument.symbol == symbol, Instrument.data_source == REAL_LIVE_SOURCE
        )
    )
    if row is None:
        row = Instrument(
            symbol=symbol,
            exchange=spot.exchange,
            segment=spot.segment,
            name=f"{underlying} live spot (Flattrade ticks)",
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
    elif row.instrument_token != token:
        row.instrument_token = token
        db.commit()
    return row
