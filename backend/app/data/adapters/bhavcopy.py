"""Bhavcopy: user-supplied NSE F&O end-of-day files (D54, D62). Daily bars only.

Accepts UDiFF CSV and FNO_BC*.DAT. The DAT layout is not verified; it is read with the same column
names, and the delimiter is detected from the header. Nothing is fetched from nseindia.com.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.money import price
from app.core.time import IST, as_utc
from app.data.adapters.base import DataAdapter
from app.data.service import run_ingestion
from app.data.types import FetchResult, RawBar
from app.db.models import Instrument
from app.fno.layouts import UDIFF_BHAVCOPY, check_columns
from app.fno.rates import rate
from app.fno.real_contracts import (
    BHAVCOPY_ADAPTER,
    BHAVCOPY_SOURCE,
    mixing_refusal,
    real_contract_symbol,
)

INSTRUMENT_KINDS: dict[str, str] = {"IDF": "FUT", "STF": "FUT", "IDO": "OPT", "STO": "OPT"}
DELIMITERS = (",", "|", ";", "\t")
FILE_SUFFIXES = (".csv", ".dat")


@dataclass(frozen=True)
class BhavRow:
    symbol: str
    underlying: str
    kind: str
    expiry: date
    strike: Decimal | None
    option_type: str | None
    lot_size: int
    bar: RawBar


def delimiter_of(text: str) -> str:
    header = text.split("\n", 1)[0]
    return max(DELIMITERS, key=header.count)


def _dec(raw: str) -> Decimal:
    value = Decimal(raw.strip())
    if not value.is_finite():
        raise ValueError("non-finite number")
    return price(value)


def _row(raw: dict[str, str]) -> BhavRow:
    col = UDIFF_BHAVCOPY
    kind = INSTRUMENT_KINDS.get(raw[col["instrument_type"]].strip().upper())
    if kind is None:
        raise ValueError("instrument type is not a futures or options code")
    underlying = raw[col["underlying"]].strip().upper()
    expiry = date.fromisoformat(raw[col["expiry"]].strip())
    trade_day = date.fromisoformat(raw[col["trade_date"]].strip())
    strike: Decimal | None = None
    option_type: str | None = None
    if kind == "OPT":
        strike = _dec(raw[col["strike"]])
        option_type = raw[col["option_type"]].strip().upper()
        if option_type not in ("CE", "PE"):
            raise ValueError("option type is not CE or PE")
    lot_size = int(raw[col["lot_size"]].strip())
    if lot_size <= 0:
        raise ValueError("lot size must be positive")
    open_interest = Decimal(raw[col["open_interest"]].strip() or "0")
    bar = RawBar(
        ts_utc=as_utc(IST.localize(datetime.combine(trade_day, time.min))),
        open=_dec(raw[col["open"]]),
        high=_dec(raw[col["high"]]),
        low=_dec(raw[col["low"]]),
        close=_dec(raw[col["close"]]),
        volume=_dec(raw[col["volume"]]),
        open_interest=open_interest,
    )
    return BhavRow(
        symbol=real_contract_symbol(underlying, kind, expiry, strike, option_type),
        underlying=underlying,
        kind=kind,
        expiry=expiry,
        strike=strike,
        option_type=option_type,
        lot_size=lot_size,
        bar=bar,
    )


def parse_bhavcopy(text: str, file_name: str) -> tuple[list[BhavRow], int]:
    """Rows and the count of rows that could not be parsed. An unknown header is an error."""
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter_of(text))
    headers = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    check_columns(headers, UDIFF_BHAVCOPY, "bhavcopy", file_name)
    rows: list[BhavRow] = []
    rejected = 0
    for raw in reader:
        try:
            rows.append(_row(raw))
        except (ValueError, InvalidOperation, KeyError, AttributeError):
            rejected += 1
    return rows, rejected


class BhavcopyAdapter(DataAdapter):
    """Reads every bhavcopy file in a folder once, then serves bars per contract symbol."""

    name = BHAVCOPY_ADAPTER

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self._rows: list[BhavRow] | None = None
        self._by_symbol: dict[str, list[RawBar]] = {}
        self.rejected_rows = 0

    def files(self) -> list[Path]:
        if not self.base_dir.is_dir():
            return []
        return sorted(
            p for p in self.base_dir.iterdir() if p.is_file() and p.suffix.lower() in FILE_SUFFIXES
        )

    def rows(self) -> list[BhavRow]:
        if self._rows is None:
            loaded: list[BhavRow] = []
            for path in self.files():
                parsed, rejected = parse_bhavcopy(path.read_text(encoding="utf-8"), path.name)
                loaded.extend(parsed)
                self.rejected_rows += rejected
            self._rows = loaded
            for row in loaded:
                self._by_symbol.setdefault(row.symbol, []).append(row.bar)
        return self._rows

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        if timeframe != "1d":
            raise ValidationError(
                "bhavcopy supplies daily bars only", details={"timeframe": timeframe}
            )
        self.rows()
        bars = sorted(self._by_symbol.get(symbol, []), key=lambda b: b.ts_utc)
        if not bars:
            raise NotFoundError(f"no bhavcopy bars for {symbol}")
        return FetchResult(bars=bars)


@dataclass
class BhavcopyImport:
    files: int = 0
    rows_rejected: int = 0
    contracts_created: int = 0
    contracts_ingested: int = 0
    bars_inserted: int = 0
    refused: list[str] = field(default_factory=list)


def import_bhavcopy(
    db: Session, base_dir: str | Path, *, window_start: datetime, window_end: datetime
) -> BhavcopyImport:
    """Create real F&O contracts from the files and ingest their daily bars. Re-running adds
    nothing. A contract whose lot size disagrees with the instrument is refused, not written."""
    adapter = BhavcopyAdapter(base_dir)
    rows = adapter.rows()
    report = BhavcopyImport(files=len(adapter.files()), rows_rejected=adapter.rejected_rows)
    first: dict[str, BhavRow] = {}
    lots: dict[str, set[int]] = {}
    for row in rows:
        first.setdefault(row.symbol, row)
        lots.setdefault(row.symbol, set()).add(row.lot_size)
    tick = Decimal(str(rate("tick_size")))
    for symbol in sorted(first):
        sample = first[symbol]
        if len(lots[symbol]) > 1:
            report.refused.append(f"{symbol}: lot size differs between files")
            continue
        lot = next(iter(lots[symbol]))
        instrument = db.scalar(
            select(Instrument).where(Instrument.symbol == symbol, Instrument.exchange == "NSE")
        )
        if instrument is None:
            instrument = Instrument(
                symbol=symbol,
                exchange="NSE",
                segment=sample.kind,
                name=f"{symbol} NSE BHAVCOPY",
                lot_size=lot,
                tick_size=tick,
                underlying_symbol=sample.underlying,
                expiry_date=sample.expiry,
                strike=sample.strike,
                option_type=sample.option_type,
                data_source=BHAVCOPY_SOURCE,
                active=True,
            )
            db.add(instrument)
            db.flush()
            report.contracts_created += 1
        elif instrument.lot_size != lot:
            report.refused.append(
                f"{symbol}: file lot {lot} differs from instrument lot {instrument.lot_size}"
            )
            continue
        refusal = mixing_refusal(instrument, adapter.name)
        if refusal:
            report.refused.append(refusal)
            continue
        job = run_ingestion(db, adapter, instrument, "1d", window_start, window_end)
        if job.status == "SUCCEEDED":
            report.contracts_ingested += 1
            report.bars_inserted += job.rows_ingested
        else:
            report.refused.append(f"{symbol}: {job.error}")
    return report
