"""Scrip master: the broker's public contract files for F&O lot sizes, expiries and tokens
(D54, D63, D119), and its index lists.

The real layout is in `layouts.py`. A file that does not match is refused whole; a row that does not
parse is counted and skipped, never repaired or guessed. Lot-size history is kept per contract
(D69), starting at the first capture date. A later lot change is dated at the capture that first
shows it, so earlier trade dates fail closed (LotSizeError). One snapshot row per date and file
keeps the digest.
"""

from __future__ import annotations

import csv
import hashlib
import io
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import FnoUnderlying, Instrument, InstrumentLotSize, InstrumentMasterSnapshot
from app.fno.layouts import SCRIP_MASTER_CSV, check_columns
from app.fno.real_contracts import (
    SCRIP_MASTER_LOT_SOURCE,
    SCRIP_MASTER_SOURCE,
    real_contract_symbol,
)

# Instrument code -> (kind, family). Everything else in a contract file is ignored and counted.
DERIVATIVE_CODES = {
    "FUTIDX": ("FUT", "index"),
    "FUTSTK": ("FUT", "stock"),
    "OPTIDX": ("OPT", "index"),
    "OPTSTK": ("OPT", "stock"),
}
# The file's exchange code -> the exchange stored on the contract. Derivatives trade on NFO (NSE)
# and BFO (BSE); the stored exchange is the one the existing code keys contracts by.
VENUES = {"NFO": "NSE", "BFO": "BSE"}
MAX_SYMBOL = 50
MAX_TOKEN = 20
MAX_LOT = 10_000_000
MAX_STRIKE = Decimal("100000000")
SOURCE_SEPARATOR = ":"


@dataclass(frozen=True)
class ScripRow:
    symbol: str  # the canonical contract symbol, e.g. NIFTY-OPT-2026-12-29-24000-CE
    token: str
    underlying: str
    kind: str  # FUT | OPT
    expiry: date
    strike: Decimal | None
    option_type: str | None
    lot_size: int
    exchange: str = "NSE"  # stored exchange: NSE (NFO) or BSE (BFO)
    family: str = "index"  # index | stock

    @property
    def venue(self) -> str:
        return "NFO" if self.exchange == "NSE" else "BFO"


@dataclass
class ScripParse:
    rows: list[ScripRow] = field(default_factory=list)
    ignored: int = 0  # rows that are not index or stock derivatives
    rejected: int = 0  # derivative rows with an unreadable field
    rejected_by: Counter[str] = field(default_factory=Counter)  # reason -> rows
    kind: str | None = None  # nfo_index | nfo_stock | bfo_index | bfo_stock, from the rows

    @property
    def underlyings(self) -> set[str]:
        return {r.underlying for r in self.rows}


class _Unreadable(Exception):
    """A row that cannot be used. The text is the reason that is counted."""


def _text(raw: dict[str, str], key: str, limit: int) -> str:
    value = (raw.get(SCRIP_MASTER_CSV[key]) or "").strip()
    if len(value) > limit or not value.isprintable():
        raise _Unreadable(f"{key} is too long or has characters that are not allowed")
    return value


def _expiry(raw: str) -> date:
    try:
        return datetime.strptime(raw.strip(), "%d-%b-%Y").date()
    except ValueError:
        raise _Unreadable("expiry is not DD-MMM-YYYY") from None


def _row(raw: dict[str, str], code: str) -> ScripRow:
    kind, family = DERIVATIVE_CODES[code]
    venue = _text(raw, "exchange", 4).upper()
    if venue not in VENUES:
        raise _Unreadable("exchange is not NFO or BFO")
    symbol = _text(raw, "name", MAX_SYMBOL)
    underlying = symbol.upper()
    trading = _text(raw, "tradingsymbol", 80)
    if not trading.upper().startswith(underlying):
        raise _Unreadable("tradingsymbol does not start with the underlying")
    token = _text(raw, "token", MAX_TOKEN)
    if not token.isdigit():
        raise _Unreadable("token is not a number")
    try:
        lot_size = int(_text(raw, "lot_size", 12))
        expiry = _expiry(raw.get(SCRIP_MASTER_CSV["expiry"], ""))
        option_type = (raw.get(SCRIP_MASTER_CSV["option_type"]) or "").strip().upper()
        strike: Decimal | None = None
        if kind == "OPT":
            if option_type not in ("CE", "PE"):
                raise _Unreadable("an option needs CE or PE")
            strike = Decimal(_text(raw, "strike", 20))
            if not strike.is_finite() or not Decimal(0) < strike < MAX_STRIKE:
                raise _Unreadable("an option needs a positive strike")
        elif option_type not in ("XX", ""):
            raise _Unreadable("a future has no option type")
    except (ValueError, InvalidOperation):
        raise _Unreadable("a number is not readable") from None
    if not 0 < lot_size <= MAX_LOT:
        raise _Unreadable("lot size is not positive")
    return ScripRow(
        symbol=real_contract_symbol(underlying, kind, expiry, strike, option_type or None),
        token=token,
        underlying=underlying,
        kind=kind,
        expiry=expiry,
        strike=strike,
        option_type=option_type if kind == "OPT" else None,
        lot_size=lot_size,
        exchange=VENUES[venue],
        family=family,
    )


def _reader(text: str, file_name: str) -> csv.DictReader[str]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    check_columns(headers, SCRIP_MASTER_CSV, "scrip master", file_name)
    return reader


def parse_scrip_master(text: str, file_name: str = "scrip master") -> ScripParse:
    """A derivatives file (NFO or BFO, index or stock). A file that mixes kinds is refused, so one
    import always replaces one complete set."""
    parsed = ScripParse()
    seen: set[str] = set()
    kinds: set[str] = set()
    for raw in _reader(text, file_name):
        code = (raw.get(SCRIP_MASTER_CSV["instrument_type"]) or "").strip().upper()
        if code not in DERIVATIVE_CODES:
            parsed.ignored += 1
            continue
        try:
            row = _row(raw, code)
        except _Unreadable as problem:
            parsed.rejected += 1
            parsed.rejected_by[str(problem)] += 1
            continue
        if row.symbol in seen:
            parsed.rejected += 1
            parsed.rejected_by["the same contract is listed twice"] += 1
            continue
        seen.add(row.symbol)
        kinds.add(f"{row.venue.lower()}_{row.family}")
        parsed.rows.append(row)
    if len(kinds) > 1:
        raise ValidationError(
            "this file mixes derivative kinds", details={"file": file_name, "kinds": sorted(kinds)}
        )
    parsed.kind = next(iter(kinds), None)
    return parsed


def scrip_digest(rows: list[ScripRow]) -> str:
    lines = sorted(f"{r.exchange}|{r.symbol}|{r.token}|{r.lot_size}" for r in rows)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ the index lists


@dataclass(frozen=True)
class ListedIndex:
    exchange: str  # NSE | BSE
    token: str
    symbol: str  # the exchange's symbol: NIFTY for Nifty 50, the name itself for most indices
    name: str  # the display name (Tradingsymbol)


@dataclass(frozen=True)
class ListedEquity:
    token: str
    symbol: str
    tradingsymbol: str


@dataclass
class IndexParse:
    exchange: str = "NSE"
    indices: list[ListedIndex] = field(default_factory=list)
    equities: dict[str, ListedEquity] = field(default_factory=dict)  # EQ series, NSE list only
    ignored: int = 0
    rejected: int = 0
    duplicates: list[str] = field(default_factory=list)  # names listed twice; the first is kept


INDEX_CODE = {"NSE": "INDEX", "BSE": "UNDIND"}


def parse_index_list(text: str, file_name: str, exchange: str) -> IndexParse:
    """The NSE list (NSE_Equity: INDEX rows, and EQ rows for spot links) or the BSE list
    (BSE_Equity: UNDIND rows). A name listed twice with different tokens is ambiguous: the first
    is kept and the repeat is reported, never merged."""
    if exchange not in INDEX_CODE:
        raise ValueError("exchange must be NSE or BSE")
    parsed = IndexParse(exchange=exchange)
    seen: set[str] = set()
    for raw in _reader(text, file_name):
        code = (raw.get(SCRIP_MASTER_CSV["instrument_type"]) or "").strip().upper()
        listed = (raw.get(SCRIP_MASTER_CSV["exchange"]) or "").strip().upper()
        wanted = (INDEX_CODE[exchange], "EQ") if exchange == "NSE" else (INDEX_CODE[exchange],)
        if listed != exchange or code not in wanted:
            parsed.ignored += 1
            continue
        try:
            symbol = _text(raw, "name", MAX_SYMBOL)
            trading = _text(raw, "tradingsymbol", 80)
            token = _text(raw, "token", MAX_TOKEN)
            if not token.isdigit():
                raise _Unreadable("token is not a number")
        except _Unreadable:
            parsed.rejected += 1
            continue
        if code == "EQ":
            parsed.equities.setdefault(symbol.upper(), ListedEquity(token, symbol, trading))
            continue
        key = symbol.upper()
        if key in seen:
            parsed.duplicates.append(symbol)
            continue
        seen.add(key)
        parsed.indices.append(ListedIndex(exchange, token, symbol, trading))
    return parsed


def index_digest(parsed: IndexParse) -> str:
    lines = sorted(f"{i.exchange}|{i.symbol}|{i.token}|{i.name}" for i in parsed.indices)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ importing contracts


@dataclass
class ScripImport:
    contracts_created: int = 0
    contracts_updated: int = 0
    contracts_deactivated: int = 0
    lot_rows_written: int = 0
    snapshot: str = ""  # created | updated | unchanged


def snapshot_source(kind: str | None) -> str:
    return SCRIP_MASTER_SOURCE if kind is None else f"{SCRIP_MASTER_SOURCE}{SOURCE_SEPARATOR}{kind}"


def _latest_lots(db: Session, underlyings: set[str]) -> dict[str, InstrumentLotSize]:
    """The newest scrip-master lot row of each contract."""
    latest: dict[str, InstrumentLotSize] = {}
    stmt = select(InstrumentLotSize).where(
        InstrumentLotSize.source == SCRIP_MASTER_LOT_SOURCE,
        InstrumentLotSize.underlying_symbol.in_(underlyings),
    )
    for lot in db.scalars(stmt):
        held = latest.get(lot.instrument_id)
        if held is None or lot.effective_from > held.effective_from:
            latest[lot.instrument_id] = lot
    return latest


def import_scrip_master(
    db: Session, parsed: ScripParse, snapshot_date: date, *, complete: bool = True
) -> ScripImport:
    """Upsert contracts, record each contract's lot-size changes dated at the snapshot, and store
    the snapshot. Refuses, before writing, a snapshot older than a contract's recorded lot history.
    A contract of this file's kind that is no longer listed and has not expired is made inactive
    when the file is `complete`; one that comes back is made active again."""
    report = ScripImport()
    if not parsed.rows:
        return report
    exchanges = {r.exchange for r in parsed.rows}
    scope = parsed.underlyings | {
        u.key
        for u in db.scalars(
            select(FnoUnderlying).where(
                FnoUnderlying.kind == parsed.rows[0].family,
                FnoUnderlying.segment == parsed.rows[0].venue,
                FnoUnderlying.source == "scrip_master",
            )
        )
    }
    existing = {
        (i.exchange, i.symbol): i
        for i in db.scalars(
            select(Instrument).where(
                Instrument.exchange.in_(exchanges),
                Instrument.segment.in_(("FUT", "OPT")),
                Instrument.underlying_symbol.in_(scope),
            )
        )
    }
    lots = _latest_lots(db, scope)
    for row in parsed.rows:
        held = existing.get((row.exchange, row.symbol))
        latest = None if held is None else lots.get(held.id)
        if latest is not None and snapshot_date < latest.effective_from:
            raise ValidationError(
                "snapshot is older than the recorded lot history",
                details={"contract": row.symbol, "latest": latest.effective_from.isoformat()},
            )

    listed: set[tuple[str, str]] = set()
    by_row: dict[tuple[str, str], Instrument] = {}
    for row in parsed.rows:
        key = (row.exchange, row.symbol)
        listed.add(key)
        instrument = existing.get(key)
        if instrument is None:
            instrument = Instrument(
                symbol=row.symbol,
                exchange=row.exchange,
                segment=row.kind,
                name=f"{row.symbol} {row.venue} SCRIP MASTER",
                lot_size=row.lot_size,
                instrument_token=row.token,
                underlying_symbol=row.underlying,
                expiry_date=row.expiry,
                strike=row.strike,
                option_type=row.option_type,
                data_source=SCRIP_MASTER_SOURCE,
                active=True,
            )
            db.add(instrument)
            report.contracts_created += 1
        elif (
            instrument.lot_size != row.lot_size
            or instrument.instrument_token != row.token
            or not instrument.active
        ):
            instrument.lot_size = row.lot_size
            instrument.instrument_token = row.token
            instrument.active = True
            report.contracts_updated += 1
        by_row[key] = instrument
    if complete:
        for key, instrument in existing.items():
            if (
                key not in listed
                and instrument.active
                and instrument.data_source == SCRIP_MASTER_SOURCE
                and instrument.expiry_date is not None
                and instrument.expiry_date >= snapshot_date
            ):
                instrument.active = False
                report.contracts_deactivated += 1
    db.flush()

    same_day: dict[str, InstrumentLotSize] = {
        lot.instrument_id: lot
        for lot in db.scalars(
            select(InstrumentLotSize).where(
                InstrumentLotSize.source == SCRIP_MASTER_LOT_SOURCE,
                InstrumentLotSize.effective_from == snapshot_date,
                InstrumentLotSize.underlying_symbol.in_(scope),
            )
        )
    }
    new_lots: list[InstrumentLotSize] = []
    for row in parsed.rows:
        instrument = by_row[(row.exchange, row.symbol)]
        latest = lots.get(instrument.id)
        if latest is not None and latest.lot_size == row.lot_size:
            continue
        today = same_day.get(instrument.id)
        if today is not None:
            today.lot_size = row.lot_size
        else:
            new_lots.append(
                InstrumentLotSize(
                    underlying_symbol=row.underlying,
                    instrument_id=instrument.id,
                    effective_from=snapshot_date,
                    lot_size=row.lot_size,
                    source=SCRIP_MASTER_LOT_SOURCE,
                )
            )
        report.lot_rows_written += 1
    db.add_all(new_lots)

    report.snapshot = store_snapshot(
        db, snapshot_source(parsed.kind), snapshot_date, scrip_digest(parsed.rows), len(parsed.rows)
    )
    db.flush()
    return report


def store_snapshot(
    db: Session, source: str, snapshot_date: date, digest: str, row_count: int
) -> str:
    """One snapshot row per date and file kind, with the digest of what was imported. Returns
    created, updated or unchanged."""
    snap = db.scalar(
        select(InstrumentMasterSnapshot).where(
            InstrumentMasterSnapshot.snapshot_date == snapshot_date,
            InstrumentMasterSnapshot.source == source,
        )
    )
    if snap is None:
        db.add(
            InstrumentMasterSnapshot(
                snapshot_date=snapshot_date, source=source, sha256=digest, row_count=row_count
            )
        )
        return "created"
    if snap.sha256 == digest and snap.row_count == row_count:
        return "unchanged"
    snap.sha256 = digest
    snap.row_count = row_count
    return "updated"
