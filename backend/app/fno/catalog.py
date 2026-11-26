"""Upsert SYNTHETIC futures into the instrument master. Idempotent. Not a scrape of nseindia.com."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import now_utc, to_ist
from app.data.synthetic import first_synthetic_session
from app.db.models import Instrument, InstrumentLotSize, InstrumentMasterSnapshot
from app.fno.lots import LotRow, lot_size_as_of
from app.fno.rates import rate
from app.fno.real_contracts import SCRIP_MASTER_LOT_SOURCE
from app.fno.synthetic import (
    LOT_SOURCE,
    SOURCE,
    ContractSpec,
    all_synthetic_contracts,
    snapshot_digest,
)


def _as_of(as_of: date | None) -> date:
    return as_of if as_of is not None else to_ist(now_utc()).date()


def upsert_synthetic_contracts(db: Session, as_of: date | None = None) -> int:
    """Insert or refresh synthetic futures, lot-size rows, and one snapshot. Returns contracts
    touched."""
    day = _as_of(as_of)
    specs = all_synthetic_contracts(day)
    tick = Decimal(str(rate("tick_size")))
    session_start = first_synthetic_session(now_utc())
    lots_written: set[str] = set()
    for spec in specs:
        row = db.scalar(
            select(Instrument).where(Instrument.symbol == spec.symbol, Instrument.exchange == "NSE")
        )
        if row is None:
            row = Instrument(
                symbol=spec.symbol,
                exchange="NSE",
                segment="FUT",
                name=f"{spec.symbol} SYNTHETIC",
                lot_size=spec.lot_size,
                tick_size=tick,
                underlying_symbol=spec.underlying,
                expiry_date=spec.expiry,
                data_source=SOURCE,
                active=True,
            )
            db.add(row)
        else:
            row.segment = "FUT"
            row.name = f"{spec.symbol} SYNTHETIC"
            row.lot_size = spec.lot_size
            row.tick_size = tick
            row.underlying_symbol = spec.underlying
            row.expiry_date = spec.expiry
            row.data_source = SOURCE
            row.active = True
        # One underlying-level row per date. Pending inserts are invisible to the next select.
        if spec.underlying not in lots_written:
            _upsert_lot(db, spec, session_start)
            lots_written.add(spec.underlying)
    digest = snapshot_digest(specs)
    snap = db.scalar(
        select(InstrumentMasterSnapshot).where(
            InstrumentMasterSnapshot.snapshot_date == day,
            InstrumentMasterSnapshot.source == SOURCE,
        )
    )
    if snap is None:
        db.add(
            InstrumentMasterSnapshot(
                snapshot_date=day,
                source=SOURCE,
                sha256=digest,
                row_count=len(specs),
            )
        )
    else:
        snap.sha256 = digest
        snap.row_count = len(specs)
    db.flush()
    return len(specs)


def _upsert_lot(db: Session, spec: ContractSpec, session_start: date) -> None:
    """One SYNTHETIC lot series per underlying, starting at the first synthetic session (D60).
    The earliest row keeps its date; later runs only refresh its lot size, so the history does not
    move forward each day."""
    first = db.scalar(
        select(InstrumentLotSize)
        .where(
            InstrumentLotSize.underlying_symbol == spec.underlying,
            InstrumentLotSize.instrument_id == "",
            InstrumentLotSize.source == LOT_SOURCE,
        )
        .order_by(InstrumentLotSize.effective_from)
        .limit(1)
    )
    if first is None:
        db.add(
            InstrumentLotSize(
                underlying_symbol=spec.underlying,
                instrument_id="",
                effective_from=session_start,
                lot_size=spec.lot_size,
                source=LOT_SOURCE,
            )
        )
    else:
        first.lot_size = spec.lot_size


def lot_rows(db: Session, underlying: str) -> list[LotRow]:
    rows = db.scalars(
        select(InstrumentLotSize).where(
            InstrumentLotSize.underlying_symbol == underlying,
            InstrumentLotSize.source.in_((LOT_SOURCE, SCRIP_MASTER_LOT_SOURCE)),
        )
    ).all()
    # One lot series per underlying: scrip-master history replaces synthetic history (D63).
    scrip = any(r.source == SCRIP_MASTER_LOT_SOURCE for r in rows)
    chosen = SCRIP_MASTER_LOT_SOURCE if scrip else LOT_SOURCE
    return [
        LotRow(
            effective_from=r.effective_from,
            lot_size=r.lot_size,
            instrument_id=r.instrument_id,
            underlying_symbol=r.underlying_symbol,
        )
        for r in rows
        if r.source == chosen
    ]


def lot_on(db: Session, underlying: str, as_of: date, instrument_id: str = "") -> int:
    """Lot size on `as_of` from the SYNTHETIC series. No history raises LotSizeError (fail closed,
    D55); callers turn it into a refusal."""
    return lot_size_as_of(
        lot_rows(db, underlying), as_of, instrument_id=instrument_id, underlying_symbol=underlying
    )
