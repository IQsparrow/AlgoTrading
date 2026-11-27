"""Provider-neutral bar types shared by adapters, validation, and ingest."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class RawBar:
    ts_utc: datetime  # bar open time, timezone-aware UTC
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    open_interest: Decimal | None = None
    spread: Decimal | None = None  # Forex: ask minus bid, in price units; OHLC is the mid
    flags: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class FetchResult:
    bars: list[RawBar]
    rejected_rows: int = 0  # rows the adapter could not parse
