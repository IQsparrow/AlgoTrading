"""The events every adapter produces and every engine reads.

Prices are whole ticks and quantities whole lot steps (integers), so grouping and sums are exact.
Times are UTC milliseconds since the epoch: `exchange_ts_ms` is the venue's, `received_ts_ms` ours.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

Side = Literal["BUY", "SELL"]
Level = tuple[int, int]  # (price in ticks, quantity in lot steps)


class InvalidData(ValueError):
    """A venue message that cannot be trusted: missing field, bad number or off the grid."""


@dataclass(frozen=True)
class InstrumentSpec:
    venue: str
    symbol: str
    instrument_type: str  # PERPETUAL; spot XAUUSD is a different instrument on a different venue
    base_asset: str
    quote_asset: str
    tick_size: Decimal
    step_size: Decimal
    price_precision: int
    qty_precision: int
    contract_multiplier: Decimal  # base-asset units per 1.0 of quantity
    data_source: str
    simulated: bool = False

    @property
    def instrument_id(self) -> str:
        return f"{self.venue}:{self.symbol}"

    def ticks(self, value: Any) -> int:
        return _units(value, self.tick_size, "price")

    def steps(self, value: Any) -> int:
        return _units(value, self.step_size, "quantity")

    def price_text(self, ticks: int) -> str:
        return f"{ticks * self.tick_size:.{self.price_precision}f}"

    def qty_text(self, steps: int) -> str:
        return f"{steps * self.step_size:.{self.qty_precision}f}"


def _units(value: Any, unit: Decimal, what: str) -> int:
    if not isinstance(value, str | int | Decimal) or isinstance(value, bool):
        raise InvalidData(f"{what} must arrive as text, got {type(value).__name__}")
    try:
        number = Decimal(value) / unit
        if number < 0 or number != number.to_integral_value():
            raise InvalidData(f"{what} {value} is negative or not a multiple of {unit}")
    except InvalidOperation as exc:
        raise InvalidData(f"{what} {value!r} is not a number") from exc
    return int(number)


@dataclass(frozen=True)
class DepthSnapshot:
    last_update_id: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]
    exchange_ts_ms: int
    received_ts_ms: int
    # False when the venue cut the side at its limit: what rests further out is then unknown.
    bids_complete: bool = True
    asks_complete: bool = True


@dataclass(frozen=True)
class DepthUpdate:
    """Absolute quantities for the levels that changed; 0 removes the level."""

    first_id: int
    final_id: int
    prev_final_id: int
    bids: tuple[Level, ...]
    asks: tuple[Level, ...]
    exchange_ts_ms: int
    received_ts_ms: int


@dataclass(frozen=True)
class TradePrint:
    trade_id: int
    price: int
    qty: int
    normal_qty: int | None  # without retail-price-improvement fills, when the venue says
    aggressor: Side
    exchange_ts_ms: int
    received_ts_ms: int
    source_event: str  # "aggTrade": several fills at one price, not one exchange fill
    first_fill_id: int | None = None
    last_fill_id: int | None = None
