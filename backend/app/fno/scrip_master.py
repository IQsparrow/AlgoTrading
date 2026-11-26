"""Scrip master: broker instrument dump for F&O lot sizes, expiries and tokens (D54, D63).

Lot-size history starts at the first capture date for each underlying. A later lot change is dated
at the capture that first shows it, so earlier trade dates fail closed (LotSizeError). One snapshot
row per date and source keeps the file digest.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import Instrument, InstrumentLotSize, InstrumentMasterSnapshot
from app.fno.layouts import SCRIP_MASTER_CSV, check_columns
from app.fno.real_contracts import (
    SCRIP_MASTER_LOT_SOURCE,
    SCRIP_MASTER_SOURCE,
    real_contract_symbol,
)

DERIVATIVE_CODES = ("FUT", "CE", "PE")


@dataclass(frozen=True)
class ScripRow:
    symbol: str
    token: str
    underlying: str
    kind: str
    expiry: date
    strike: Decimal | None
    option_type: str | None
    lot_size: int
    tick_size: Decimal


@dataclass
class ScripParse:
    rows: list[ScripRow] = field(default_factory=list)
    ignored: int = 0  # equities and other non-derivative rows
    rejected: int = 0  # derivative rows with an unreadable field


def _expiry(raw: str) -> date:
    text = raw.strip()
    try:
        return datetime.strptime(text, "%d%b%Y").date()
    except ValueError:
        return date.fromisoformat(text)


def _row(raw: dict[str, str]) -> ScripRow:
    col = SCRIP_MASTER_CSV
    code = raw[col["instrument_type"]].strip().upper()
    underlying = raw[col["name"]].strip().upper()
    if not underlying:
        raise ValueError("missing underlying name")
    expiry = _expiry(raw[col["expiry"]])
    kind = "FUT" if code == "FUT" else "OPT"
    option_type = None if kind == "FUT" else code
    strike = None if kind == "FUT" else Decimal(raw[col["strike"]].strip())
    lot_size = int(raw[col["lot_size"]].strip())
    tick_size = Decimal(raw[col["tick_size"]].strip())
    if lot_size <= 0 or tick_size <= 0:
        raise ValueError("lot size and tick size must be positive")
    return ScripRow(
        symbol=real_contract_symbol(underlying, kind, expiry, strike, option_type),
        token=raw[col["token"]].strip(),
        underlying=underlying,
        kind=kind,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        lot_size=lot_size,
        tick_size=tick_size,
    )


def parse_scrip_master(text: str, file_name: str = "scrip master") -> ScripParse:
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    check_columns(headers, SCRIP_MASTER_CSV, "scrip master", file_name)
    parsed = ScripParse()
    for raw in reader:
        if raw[SCRIP_MASTER_CSV["instrument_type"]].strip().upper() not in DERIVATIVE_CODES:
            parsed.ignored += 1
            continue
        try:
            parsed.rows.append(_row(raw))
        except (ValueError, InvalidOperation, AttributeError):
            parsed.rejected += 1
    return parsed


def scrip_digest(rows: list[ScripRow]) -> str:
    lines = sorted(f"{r.symbol}|{r.token}|{r.lot_size}|{r.tick_size}" for r in rows)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


@dataclass
class ScripImport:
    contracts_created: int = 0
    contracts_updated: int = 0
    lot_rows_written: int = 0
    snapshot: str = ""  # created | updated | unchanged


def _latest_lot_row(db: Session, underlying: str) -> InstrumentLotSize | None:
    return db.scalar(
        select(InstrumentLotSize)
        .where(
            InstrumentLotSize.underlying_symbol == underlying,
            InstrumentLotSize.instrument_id == "",
            InstrumentLotSize.source == SCRIP_MASTER_LOT_SOURCE,
        )
        .order_by(InstrumentLotSize.effective_from.desc())
        .limit(1)
    )


def import_scrip_master(db: Session, parsed: ScripParse, snapshot_date: date) -> ScripImport:
    """Upsert contracts, record lot-size changes dated at the snapshot, and store the snapshot.
    Refuses, before writing, a file with two lot sizes for one underlying or a snapshot older than
    the recorded lot history."""
    lots: dict[str, set[int]] = {}
    for row in parsed.rows:
        lots.setdefault(row.underlying, set()).add(row.lot_size)
    conflicts = {u: sorted(v) for u, v in lots.items() if len(v) > 1}
    if conflicts:
        raise ValidationError(
            "scrip master has more than one lot size for an underlying",
            details={"underlyings": conflicts},
        )
    for underlying in lots:
        latest = _latest_lot_row(db, underlying)
        if latest is not None and snapshot_date < latest.effective_from:
            raise ValidationError(
                "snapshot is older than the recorded lot history",
                details={"underlying": underlying, "latest": latest.effective_from.isoformat()},
            )

    report = ScripImport()
    for row in parsed.rows:
        instrument = db.scalar(
            select(Instrument).where(Instrument.symbol == row.symbol, Instrument.exchange == "NSE")
        )
        if instrument is None:
            db.add(
                Instrument(
                    symbol=row.symbol,
                    exchange="NSE",
                    segment=row.kind,
                    name=f"{row.symbol} NSE SCRIP MASTER",
                    lot_size=row.lot_size,
                    tick_size=row.tick_size,
                    instrument_token=row.token,
                    underlying_symbol=row.underlying,
                    expiry_date=row.expiry,
                    strike=row.strike,
                    option_type=row.option_type,
                    data_source=SCRIP_MASTER_SOURCE,
                    active=True,
                )
            )
            report.contracts_created += 1
            continue
        changed = (
            instrument.lot_size != row.lot_size
            or instrument.tick_size != row.tick_size
            or instrument.instrument_token != row.token
        )
        if changed:
            instrument.lot_size = row.lot_size
            instrument.tick_size = row.tick_size
            instrument.instrument_token = row.token
            report.contracts_updated += 1
    db.flush()

    for underlying, sizes in sorted(lots.items()):
        lot = next(iter(sizes))
        latest = _latest_lot_row(db, underlying)
        if latest is not None and latest.lot_size == lot:
            continue
        same_day = db.scalar(
            select(InstrumentLotSize).where(
                InstrumentLotSize.underlying_symbol == underlying,
                InstrumentLotSize.instrument_id == "",
                InstrumentLotSize.effective_from == snapshot_date,
                InstrumentLotSize.source == SCRIP_MASTER_LOT_SOURCE,
            )
        )
        if same_day is not None:
            same_day.lot_size = lot
        else:
            db.add(
                InstrumentLotSize(
                    underlying_symbol=underlying,
                    instrument_id="",
                    effective_from=snapshot_date,
                    lot_size=lot,
                    source=SCRIP_MASTER_LOT_SOURCE,
                )
            )
        report.lot_rows_written += 1

    digest = scrip_digest(parsed.rows)
    snap = db.scalar(
        select(InstrumentMasterSnapshot).where(
            InstrumentMasterSnapshot.snapshot_date == snapshot_date,
            InstrumentMasterSnapshot.source == SCRIP_MASTER_SOURCE,
        )
    )
    if snap is None:
        db.add(
            InstrumentMasterSnapshot(
                snapshot_date=snapshot_date,
                source=SCRIP_MASTER_SOURCE,
                sha256=digest,
                row_count=len(parsed.rows),
            )
        )
        report.snapshot = "created"
    elif snap.sha256 == digest and snap.row_count == len(parsed.rows):
        report.snapshot = "unchanged"
    else:
        snap.sha256 = digest
        snap.row_count = len(parsed.rows)
        report.snapshot = "updated"
    db.flush()
    return report
