"""Real quotes per exchange and token (docs/20 section 2.3, D77).

Flattrade sends a zero price when a side has no quote; that is stored as None so it can never be
used as a fill price. A field absent from a partial update leaves the stored value unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from app.core.config import Settings
from app.live.clock import flattrade_to_utc

if TYPE_CHECKING:
    from app.live.feed import Frame

QUOTE_KINDS = frozenset({"tk", "tf", "dk", "df"})
PRICE_FIELDS = {"lp": "ltp", "bp1": "bid", "sp1": "ask", "c": "prev_close"}
QTY_FIELDS = {
    "bq1": "bid_qty",
    "sq1": "ask_qty",
    "v": "volume",
    "ltq": "last_qty",
    "tbq": "total_bid_qty",
    "tsq": "total_ask_qty",
}
DEPTH_LEVELS = 5
DEPTH_KINDS = frozenset({"dk", "df"})
# Wire field prefix -> (side, attribute) for level n: "bp3" is the third best bid price.
DEPTH_FIELDS = {
    "bp": ("bids", "price"),
    "bq": ("bids", "qty"),
    "bo": ("bids", "orders"),
    "sp": ("asks", "price"),
    "sq": ("asks", "qty"),
    "so": ("asks", "orders"),
}


def _number(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


@dataclass
class DepthLevel:
    """One row of the order book (C-4). A zero price or an absent field is None."""

    price: Decimal | None = None
    qty: Decimal | None = None
    orders: Decimal | None = None


def _levels() -> list[DepthLevel]:
    return [DepthLevel() for _ in range(DEPTH_LEVELS)]


@dataclass
class Quote:
    exchange: str
    token: str
    received_at: datetime
    ltp: Decimal | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    prev_close: Decimal | None = None  # Flattrade "c": the previous session's close
    bid_qty: Decimal | None = None
    ask_qty: Decimal | None = None
    volume: Decimal | None = None
    open_interest: Decimal | None = None
    prev_open_interest: Decimal | None = None  # Flattrade "poi": OI at the previous close
    exchange_ts: datetime | None = None
    # C-4: the five best bids and asks, best first. Level 1 repeats bid/ask above.
    bids: list[DepthLevel] = field(default_factory=_levels)
    asks: list[DepthLevel] = field(default_factory=_levels)
    total_bid_qty: Decimal | None = None  # Flattrade "tbq"
    total_ask_qty: Decimal | None = None  # Flattrade "tsq"
    last_qty: Decimal | None = None  # Flattrade "ltq": size of the last trade
    depth_at: datetime | None = None  # when levels beyond the first last arrived


class QuoteBook:
    """Latest quote per (exchange, token). Written only from received frames."""

    def __init__(self) -> None:
        self._quotes: dict[tuple[str, str], Quote] = {}

    def apply(self, frame: Frame, now: datetime) -> None:
        if frame.kind not in QUOTE_KINDS or not frame.exchange or not frame.token:
            return
        key = (frame.exchange, frame.token)
        quote = self._quotes.get(key) or Quote(frame.exchange, frame.token, now)
        data = frame.data
        for field_name, attr in PRICE_FIELDS.items():
            if field_name in data:
                value = _number(data[field_name])
                setattr(quote, attr, value if value is not None and value > 0 else None)
        for field_name, attr in QTY_FIELDS.items():
            if field_name in data:
                setattr(quote, attr, _number(data[field_name]))
        deep = frame.kind in DEPTH_KINDS
        for prefix, (side, attr) in DEPTH_FIELDS.items():
            levels = getattr(quote, side)
            for level in range(1, DEPTH_LEVELS + 1):
                name = f"{prefix}{level}"
                if name not in data:
                    continue
                value = _number(data[name])
                if attr == "price" and (value is None or value <= 0):
                    value = None
                setattr(levels[level - 1], attr, value)
                deep = deep or level > 1
        if deep:
            quote.depth_at = now
        if "oi" in data:
            quote.open_interest = _number(data["oi"])
        if "poi" in data:
            quote.prev_open_interest = _number(data["poi"])
        if "ft" in data:
            try:
                quote.exchange_ts = flattrade_to_utc(data["ft"])
            except (ValueError, TypeError):
                pass
        quote.received_at = now
        self._quotes[key] = quote

    def put(self, quote: Quote) -> None:
        """Store a whole normalized quote. For brokers whose wire format is not parsed here."""
        self._quotes[(quote.exchange, quote.token)] = quote

    def get(self, exchange: str, token: str) -> Quote | None:
        return self._quotes.get((exchange, token))

    def age_seconds(self, exchange: str, token: str, now: datetime) -> float | None:
        quote = self.get(exchange, token)
        if quote is None:
            return None
        return (now - quote.received_at).total_seconds()


@dataclass(frozen=True)
class QuoteRules:
    option_max_age: int = 60
    future_max_age: int = 15
    spread_max_pct: Decimal = Decimal("2")
    spread_min_ticks: int = 2

    def max_age(self, is_option: bool) -> int:
        return self.option_max_age if is_option else self.future_max_age

    def spread_limit(self, bid: Decimal, ask: Decimal, tick: Decimal) -> Decimal:
        mid = (bid + ask) / 2
        return max(mid * self.spread_max_pct / 100, self.spread_min_ticks * tick)

    def spread_ok(self, bid: Decimal, ask: Decimal, tick: Decimal) -> bool:
        return ask - bid <= self.spread_limit(bid, ask, tick)


def rules_from_settings(settings: Settings) -> QuoteRules:
    return QuoteRules(
        option_max_age=settings.quote_max_age_option_seconds,
        future_max_age=settings.quote_max_age_future_seconds,
        spread_max_pct=settings.spread_max_pct,
        spread_min_ticks=settings.spread_min_ticks,
    )
