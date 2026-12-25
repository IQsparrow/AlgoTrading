"""The price ladder (depth of market) of one Indian contract: what rests at each price near the
market, and how much rests up to that price. Read only.

The feed shows a few levels. A price beyond the last level sent is None (unknown), never zero,
and a row that is only partly inside the range is marked: its quantity is "at least".
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.india_orderflow.book import Book
from app.india_orderflow.events import BookLevel

BID_AT_LEAST, ASK_AT_LEAST = 1, 2


@dataclass(frozen=True, slots=True)
class LadderRow:
    row: int  # covers ticks row * size to (row + 1) * size - 1
    bid: int | None
    ask: int | None
    bid_total: int | None  # all bids from the best one down to this row
    ask_total: int | None
    marks: int = 0  # BID_AT_LEAST, ASK_AT_LEAST


def middle_row(book: Book, size: int) -> int | None:
    """The row of the middle price; with one side empty (a price at its daily limit has no
    sellers) the best price of the other. None without a usable book."""
    if not book.usable or not (book.bids or book.asks):
        return None
    best_bid = max(book.bids) if book.bids else min(book.asks)
    best_ask = min(book.asks) if book.asks else best_bid
    return (best_bid + best_ask) // 2 // size


def ladder(book: Book, centre: int, half: int, size: int) -> list[LadderRow]:
    """`half` rows on each side of `centre`, highest price first."""
    low, high = max(1 if size == 1 else 0, centre - half), centre + half
    bids, asks = _by_row(book.bids, size), _by_row(book.asks, size)
    deepest_bid = min(book.bids) if book.bids else None
    deepest_ask = max(book.asks) if book.asks else None
    bid_totals = _totals(bids, range(max(bids, default=low), low - 1, -1))
    ask_totals = _totals(asks, range(min(asks, default=high), high + 1))
    found = []
    for row in range(high, low - 1, -1):
        first, last = row * size, (row + 1) * size - 1
        bid_known = deepest_bid is not None and last >= deepest_bid
        ask_known = deepest_ask is not None and first <= deepest_ask
        marks = 0
        if deepest_bid is not None and bid_known and first < deepest_bid:
            marks |= BID_AT_LEAST
        if deepest_ask is not None and ask_known and last > deepest_ask:
            marks |= ASK_AT_LEAST
        found.append(
            LadderRow(
                row=row,
                bid=bids.get(row, 0) if bid_known else None,
                ask=asks.get(row, 0) if ask_known else None,
                bid_total=bid_totals.get(row, 0) if bid_known else None,
                ask_total=ask_totals.get(row, 0) if ask_known else None,
                marks=marks,
            )
        )
    return found


def imbalance(book: Book, levels: int) -> Decimal | None:
    """(bids - asks) / (bids + asks) over the best `levels` prices of each side, from -1 to 1.
    None when a side does not show that many."""
    if not book.usable or min(len(book.bids), len(book.asks)) < levels:
        return None
    bid = sum(level.qty for level in book.bid_levels()[:levels])
    ask = sum(level.qty for level in book.ask_levels()[:levels])
    ratio = (Decimal(bid - ask) / Decimal(bid + ask)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return ratio + 0  # never "-0.00"


def _by_row(side: dict[int, BookLevel], size: int) -> dict[int, int]:
    rows: dict[int, int] = {}
    for price, level in side.items():
        rows[price // size] = rows.get(price // size, 0) + level.qty
    return rows


def _totals(rows: dict[int, int], outward: range) -> dict[int, int]:
    """Running totals from the best row outward."""
    totals, running = {}, 0
    for row in outward:
        running += rows.get(row, 0)
        totals[row] = running
    return totals
