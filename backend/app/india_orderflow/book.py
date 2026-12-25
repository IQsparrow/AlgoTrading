"""One contract's order book as far as the provider shows it, and the figures read from it.

It holds as many levels as arrive: five on the free feed, 30 or 200 on a paid one. Two ways to
keep it: `PICTURE` (each message replaces the book) and `CHANGES` (a first picture, then changes
checked by sequence number). What lies outside the levels sent is unknown, not empty.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.india_orderflow.events import BookChange, BookLevel, BookPicture, Quality
from app.india_orderflow.providers.base import BookMode

MAX_SKEW_MS = 1000  # bids and asks sent apart count as one book only when this close in time


@dataclass(frozen=True)
class Figures:
    """Prices are in ticks; a half tick is possible for the mid and the weighted prices."""

    best_bid: int
    best_ask: int
    spread: int
    mid: Decimal
    bid_qty: int  # all visible bids
    ask_qty: int
    ratio: Decimal | None  # bid_qty / ask_qty
    imbalance: Decimal  # (bid_qty - ask_qty) / (bid_qty + ask_qty), from -1 to 1
    microprice: Decimal  # the best prices, each weighted by the other side's best quantity
    weighted_mid: Decimal  # the same, weighted by all visible quantity of each side


class Book:
    def __init__(self, mode: BookMode, expected_levels: int) -> None:
        self.mode = mode
        self.expected_levels = expected_levels  # a side, as subscribed
        self.bids: dict[int, BookLevel] = {}
        self.asks: dict[int, BookLevel] = {}
        self.sequence: int | None = None
        self.bid_ms: int | None = None
        self.ask_ms: int | None = None
        self.fault = "no book received yet"  # why the book cannot be used; "" when it can
        self.gap = False  # the fault is a missing message, not a bad one

    # ------------------------------------------------------------------ taking events

    def picture(self, event: BookPicture) -> bool:
        """Replace the sides this message carries. False when it was refused."""
        when = event.exchange_ms if event.exchange_ms is not None else event.received_ms
        problem = _side_problem(event.bids, descending=True) or _side_problem(
            event.asks, descending=False
        )
        if problem:
            self._drop(f"invalid book: {problem}")
            return False
        if event.side in ("BOTH", "BID"):
            self.bids, self.bid_ms = {level.price: level for level in event.bids}, when
        if event.side in ("BOTH", "ASK"):
            self.asks, self.ask_ms = {level.price: level for level in event.asks}, when
        self.sequence = event.sequence
        return self._settle()

    def change(self, event: BookChange) -> bool:
        if self.sequence is None or self.gap:
            self._drop("changes arrived without a first picture", gap=True)
            return False
        if event.prev_sequence != self.sequence:
            self._drop(
                f"message {self.sequence} was followed by one after {event.prev_sequence}",
                gap=True,
            )
            return False
        when = event.exchange_ms if event.exchange_ms is not None else event.received_ms
        for side, levels in ((self.bids, event.bids), (self.asks, event.asks)):
            for level in levels:
                if level.price <= 0 or level.qty < 0:
                    self._drop("invalid book: a change with a bad price or quantity")
                    return False
                if level.qty == 0:
                    side.pop(level.price, None)
                else:
                    side[level.price] = level
        self.sequence, self.bid_ms, self.ask_ms = event.sequence, when, when
        return self._settle()

    def drop(self, reason: str) -> None:
        """The connection broke: what the book held is no longer known."""
        self._drop(reason, gap=True)

    def _drop(self, reason: str, *, gap: bool = False) -> None:
        self.bids, self.asks = {}, {}
        self.sequence = self.bid_ms = self.ask_ms = None
        self.fault, self.gap = reason, gap

    def _settle(self) -> bool:
        """After a message was applied: is this a book that can be shown?"""
        self.gap = False
        if self.bid_ms is None or self.ask_ms is None:
            self.fault = "only one side has arrived"
        elif abs(self.bid_ms - self.ask_ms) > MAX_SKEW_MS:
            self.fault = "bids and asks are not of the same moment"
        elif self.bids and self.asks and max(self.bids) >= min(self.asks):
            self._drop("invalid book: the best bid is not below the best ask")
            return False
        else:
            self.fault = ""
        return True

    # ------------------------------------------------------------------ reading

    @property
    def usable(self) -> bool:
        return not self.fault

    @property
    def partial(self) -> bool:
        return min(len(self.bids), len(self.asks)) < self.expected_levels

    def quality(self, best: Quality) -> Quality:
        if not self.usable:
            return Quality.GAP_DETECTED if self.gap else Quality.UNKNOWN
        return Quality.PARTIAL if self.partial else best

    def bid_levels(self) -> list[BookLevel]:
        return [self.bids[price] for price in sorted(self.bids, reverse=True)]

    def ask_levels(self) -> list[BookLevel]:
        return [self.asks[price] for price in sorted(self.asks)]

    def known_range(self) -> tuple[int, int] | None:
        """From the deepest bid sent to the deepest ask sent. Inside it a price without a level
        is truly empty; outside it nothing is known."""
        if not self.usable or not self.bids or not self.asks:
            return None
        return min(self.bids), max(self.asks)

    def figures(self) -> Figures | None:
        """None unless both sides are there: a figure from half a book would mislead."""
        if not self.usable or not self.bids or not self.asks:
            return None
        best_bid, best_ask = max(self.bids), min(self.asks)
        bid_qty = sum(level.qty for level in self.bids.values())
        ask_qty = sum(level.qty for level in self.asks.values())
        top_bid, top_ask = self.bids[best_bid].qty, self.asks[best_ask].qty
        return Figures(
            best_bid=best_bid,
            best_ask=best_ask,
            spread=best_ask - best_bid,
            mid=Decimal(best_bid + best_ask) / 2,
            bid_qty=bid_qty,
            ask_qty=ask_qty,
            ratio=Decimal(bid_qty) / ask_qty,
            imbalance=Decimal(bid_qty - ask_qty) / (bid_qty + ask_qty),
            microprice=Decimal(best_bid * top_ask + best_ask * top_bid) / (top_bid + top_ask),
            weighted_mid=Decimal(best_bid * ask_qty + best_ask * bid_qty) / (bid_qty + ask_qty),
        )


def _side_problem(levels: tuple[BookLevel, ...], *, descending: bool) -> str:
    """A side must have positive prices and quantities, best first, no price twice."""
    previous: int | None = None
    for level in levels:
        if level.price <= 0 or level.qty <= 0:
            return "a level without a price or a quantity"
        if previous is not None and (
            level.price >= previous if descending else level.price <= previous
        ):
            return "levels are not in order of price"
        previous = level.price
    return ""
