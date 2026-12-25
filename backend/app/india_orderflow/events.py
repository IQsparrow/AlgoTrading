"""The events every provider produces and every engine reads (docs/indian-orderflow/03).

Prices are whole ticks and quantities whole units (integers). Times are UTC milliseconds:
`exchange_ms` is the provider's, `received_ms` ours. A field the provider does not send is None,
never zero.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum
from typing import Literal

from app.orderflow.types import InvalidData

# A price arrives as a floating-point number. This much of a tick is float noise; more is a
# price off the grid, which is refused.
GRID_TOLERANCE = Decimal("0.0001")

BookSide = Literal["BOTH", "BID", "ASK"]
TradeSide = Literal["BUY", "SELL"]
SideSource = Literal["EXCHANGE", "ESTIMATED"]


class Quality(StrEnum):
    VERIFIED = "VERIFIED"  # sequence numbers and exchange trades: no provider on a free feed
    PROVIDER_AGGREGATED = "PROVIDER_AGGREGATED"  # the broker's picture of the book
    ESTIMATED = "ESTIMATED"  # figures we derive
    PARTIAL = "PARTIAL"  # fewer levels than the provider normally sends, or one side missing
    STALE = "STALE"  # no message for a while in market hours
    GAP_DETECTED = "GAP_DETECTED"  # a reconnect or a missing sequence number
    UNKNOWN = "UNKNOWN"  # nothing received, market closed, or the token or plan ended


@dataclass(frozen=True)
class Contract:
    """One tradable thing, named by the exchange's facts and not by any provider's key."""

    exchange: str  # NSE, BSE
    segment: str  # FO, EQ, INDEX
    underlying: str
    kind: str  # FUT, CE, PE, EQ, INDEX
    tick_size: Decimal
    lot_size: int
    expiry: date | None = None
    strike: Decimal | None = None
    weekly: bool = False

    @property
    def id(self) -> str:
        parts = [f"{self.exchange}_{self.segment}", self.underlying]
        if self.expiry is not None:
            parts.append(self.expiry.isoformat())
        if self.strike is not None:
            parts.append(format(self.strike.normalize(), "f"))
        if self.kind not in ("EQ", "INDEX"):
            parts.append(self.kind)
        return ":".join(parts)

    @property
    def venue(self) -> str:
        """The market segment as providers name it, such as NSE_FO."""
        return f"{self.exchange}_{self.segment}"

    def ticks(self, price: float | Decimal | str) -> int:
        """A price as whole ticks. Float noise is taken off; a price off the grid is refused."""
        if isinstance(price, bool) or not isinstance(price, float | Decimal | str):
            raise InvalidData(f"price must be a number, got {type(price).__name__}")
        if isinstance(price, float) and not math.isfinite(price):
            raise InvalidData(f"price {price} is not a number")
        try:
            units = Decimal(repr(price) if isinstance(price, float) else price) / self.tick_size
        except ArithmeticError as exc:
            raise InvalidData(f"price {price!r} is not a number") from exc
        nearest = units.to_integral_value(ROUND_HALF_EVEN)
        if units < 0 or abs(units - nearest) > GRID_TOLERANCE:
            raise InvalidData(f"price {price} is negative or not a multiple of {self.tick_size}")
        return int(nearest)

    def price_text(self, ticks: int | Decimal) -> str:
        places = max(0, -int(self.tick_size.normalize().as_tuple().exponent))
        return f"{ticks * self.tick_size:.{places}f}"


@dataclass(frozen=True)
class BookLevel:
    price: int
    qty: int
    orders: int | None = None  # only from a provider that sends it


@dataclass(frozen=True)
class Tick:
    provider: str
    contract_id: str
    received_ms: int
    exchange_ms: int | None = None  # time of the last trade
    last_price: int | None = None
    last_qty: int | None = None
    day_volume: int | None = None
    open_interest: int | None = None
    average_price: Decimal | None = None  # in currency: an average is not on the tick grid
    total_buy_qty: int | None = None  # the provider's totals for the whole book
    total_sell_qty: int | None = None


@dataclass(frozen=True)
class BookPicture:
    """The best levels as the provider shows them now. `side` says which sides this message
    carries: some providers send bids and asks apart."""

    provider: str
    contract_id: str
    received_ms: int
    bids: tuple[BookLevel, ...]  # best first
    asks: tuple[BookLevel, ...]  # best first
    levels_sent: int  # slots a side the provider sent, filled or not
    exchange_ms: int | None = None
    side: BookSide = "BOTH"
    sequence: int | None = None


@dataclass(frozen=True)
class BookChange:
    """Levels that changed since the message numbered `prev_sequence`; quantity 0 removes one."""

    provider: str
    contract_id: str
    received_ms: int
    bids: tuple[BookLevel, ...]
    asks: tuple[BookLevel, ...]
    sequence: int
    prev_sequence: int
    exchange_ms: int | None = None


@dataclass(frozen=True)
class Trade:
    """A real trade from the provider. Never built from ticks: a provider without trades sends
    none of these."""

    provider: str
    contract_id: str
    received_ms: int
    price: int
    qty: int
    trade_id: int
    exchange_ms: int | None = None
    side: TradeSide | None = None
    side_source: SideSource | None = None


@dataclass(frozen=True)
class FeedStatus:
    """What the provider says about the market: segment name to its state."""

    provider: str
    received_ms: int
    market: dict[str, str]
    exchange_ms: int | None = None


Event = Tick | BookPicture | BookChange | Trade | FeedStatus
