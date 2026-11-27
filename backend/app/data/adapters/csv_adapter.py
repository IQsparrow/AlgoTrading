"""CSV adapter: reads {SYMBOL}_{timeframe}.csv from a folder (free/manual data, D3).

Expected header: timestamp,open,high,low,close,volume[,open_interest]
Timestamps: ISO-8601. Naive values are interpreted as IST (NSE data convention).
"""
from __future__ import annotations

import csv
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any

from app.core.errors import NotFoundError, ValidationError
from app.core.money import price
from app.core.time import IST
from app.data.adapters.base import DataAdapter
from app.data.types import FetchResult, RawBar

REQUIRED_COLUMNS = ("timestamp", "open", "high", "low", "close", "volume")
_SAFE_SYMBOL = re.compile(r"^[A-Za-z0-9 &_.-]+$")
_CONTRACT = re.compile(r"^(?P<underlying>.+?)-(FUT|OPT)-\d{4}-\d{2}-\d{2}")


class CSVAdapter(DataAdapter):
    name = "csv"

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)

    def path_for(self, symbol: str, timeframe: str) -> Path:
        if not _SAFE_SYMBOL.match(symbol):
            raise ValidationError(f"unsafe symbol for CSV lookup: {symbol!r}")
        return self.base_dir / f"{symbol.replace(' ', '_')}_{timeframe}.csv"

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        path = self.path_for(symbol, timeframe)
        if not path.is_file():
            match = _CONTRACT.match(symbol)
            if match is None:
                raise NotFoundError(
                    f"no CSV data for {symbol} {timeframe}", details={"file": path.name}
                )
            path = self.path_for(match["underlying"], timeframe)
            if not path.is_file():
                raise NotFoundError(
                    f"no CSV data for {symbol} {timeframe}", details={"file": path.name}
                )
        with path.open(newline="", encoding="utf-8") as fh:
            return parse_csv(fh, contract=symbol)


def parse_csv(fh: IO[str], contract: str | None = None) -> FetchResult:
    reader = csv.DictReader(fh)
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        raise ValidationError("CSV is missing required columns", details={"missing": missing})
    reader.fieldnames = headers
    has_contract = "contract" in headers
    if has_contract and contract is None:
        raise ValidationError("CSV has a contract column; name one contract to read")

    bars: list[RawBar] = []
    rejected = 0
    matched = 0
    for row in reader:
        if has_contract:
            if (row.get("contract") or "").strip() != contract:
                continue
            matched += 1
        try:
            bars.append(_row_to_bar(row))
        except (ValueError, InvalidOperation, TypeError):
            rejected += 1
    if has_contract and matched == 0:
        raise NotFoundError(f"no rows for contract {contract}")
    return FetchResult(bars=bars, rejected_rows=rejected)


def _row_to_bar(row: dict[str, Any]) -> RawBar:
    ts = datetime.fromisoformat(row["timestamp"].strip())
    if ts.tzinfo is None:
        ts = IST.localize(ts)
    open_interest = (row.get("open_interest") or "").strip()
    return RawBar(
        ts_utc=ts.astimezone(UTC),
        open=_dec(row["open"]),
        high=_dec(row["high"]),
        low=_dec(row["low"]),
        close=_dec(row["close"]),
        volume=_dec(row["volume"]),
        open_interest=_dec(open_interest) if open_interest else None,
    )


def _dec(raw: str) -> Decimal:
    value = Decimal(raw.strip())
    if not value.is_finite():
        raise ValueError("non-finite number")
    return price(value)
