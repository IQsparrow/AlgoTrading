"""The price ladder (depth of market): what rests and what traded at each price near the market.

Read only. Quantities outside the proven part of the book are None (unknown), never zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.orderflow.book import BookBuilder
from app.orderflow.footprint import Volume
from app.orderflow.types import Level


@dataclass(frozen=True, slots=True)
class LadderRow:
    row: int  # covers ticks row * size to (row + 1) * size - 1
    bid: int | None
    ask: int | None
    buy: int  # traded in the window, by aggressive buyers
    sell: int


def middle_row(builder: BookBuilder, size: int) -> int | None:
    """The row of the middle price, or None without a proven two-sided book."""
    bid, ask = builder.book.best_bid, builder.book.best_ask
    if not builder.synced or bid is None or ask is None:
        return None
    return (bid + ask) // 2 // size


def ladder(
    builder: BookBuilder, traded: dict[int, Volume], centre: int, half: int, size: int
) -> list[LadderRow]:
    """`half` rows on each side of `centre`, highest price first."""
    low, high = max(0, centre - half), centre + half
    bids, asks = _by_row(builder.book.bids, size), _by_row(builder.book.asks, size)
    known_low, known_high = builder.known_low, builder.known_high
    found = []
    for row in range(high, low - 1, -1):
        first, last = row * size, (row + 1) * size - 1
        bid_known = known_low is None or first >= known_low
        ask_known = known_high is None or last <= known_high
        buy, sell = traded.get(row, (0, 0))
        found.append(
            LadderRow(
                row=row,
                bid=bids.get(row, 0) if bid_known else None,
                ask=asks.get(row, 0) if ask_known else None,
                buy=buy,
                sell=sell,
            )
        )
    return found


def _by_row(side: dict[int, int], size: int) -> dict[int, int]:
    if size == 1:
        return side
    rows: dict[int, int] = {}
    for price, qty in side.items():
        rows[price // size] = rows.get(price // size, 0) + qty
    return rows


def imbalance(builder: BookBuilder, levels: int) -> Decimal | None:
    """(bids - asks) / (bids + asks) over the best `levels` prices of each side, from -1 to 1.
    None when a side is not proven that far."""
    if not builder.synced:
        return None
    bids, asks = builder.book.top(levels)
    if not _proven(bids, levels, builder.known_low, below=True) or not _proven(
        asks, levels, builder.known_high, below=False
    ):
        return None
    bid, ask = sum(qty for _, qty in bids), sum(qty for _, qty in asks)
    if bid + ask == 0:
        return None
    return (Decimal(bid - ask) / Decimal(bid + ask)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _proven(side: list[Level], levels: int, edge: int | None, *, below: bool) -> bool:
    """True when these really are the best `levels` prices of the side."""
    if edge is None:
        return True
    if len(side) < levels:
        return False
    furthest = side[-1][0]
    return furthest >= edge if below else furthest <= edge
