"""Resting quantity by second and price: what the heatmap draws.

One column is the book at the end of one second, in the venue's time, at full price resolution. It
holds only the price range the book is proven for, so a price outside a column is *unknown* and a
zero inside it means nothing rested there. A second that could not be proven has no column.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.orderflow.book import BookBuilder

SECOND = 1_000
KEEP_SECONDS = 3_600
MAX_SIDE_TICKS = 2_500  # kept on each side of the best prices; what lies further is unknown here
MAX_QTY = 2**32 - 1

Cells = NDArray[np.uint32]


@dataclass(frozen=True, slots=True)
class Sample:
    """The book at one moment."""

    low: int  # price tick of the first cell
    cells: Cells  # quantity in lot steps for each tick from `low`
    bid: int
    ask: int


@dataclass(frozen=True, slots=True)
class Column:
    start_ms: int
    sample: Sample


@dataclass(frozen=True, slots=True)
class Rows:
    """A column summed into price rows of `row` ticks; row `n` covers ticks n*row to (n+1)*row-1."""

    first: int
    cells: Cells


def take(builder: BookBuilder) -> Sample | None:
    """The proven part of the book, or None when there is no proven two-sided book."""
    bid, ask = builder.book.best_bid, builder.book.best_ask
    if not builder.synced or bid is None or ask is None:
        return None
    low, high = max(0, bid - MAX_SIDE_TICKS), ask + MAX_SIDE_TICKS
    if builder.known_low is not None:
        low = max(low, builder.known_low)
    if builder.known_high is not None:
        high = min(high, builder.known_high)
    cells = np.zeros(high - low + 1, dtype=np.uint32)
    for side in (builder.book.bids, builder.book.asks):
        prices = np.fromiter(side.keys(), dtype=np.int64, count=len(side)) - low
        sizes = np.fromiter(side.values(), dtype=np.int64, count=len(side))
        inside = (prices >= 0) & (prices < len(cells))
        cells[prices[inside]] = np.minimum(sizes[inside], MAX_QTY)
    return Sample(low, cells, bid, ask)


def rows(sample: Sample, row: int, max_rows: int) -> Rows:
    """Only rows whose every tick is known, at most `max_rows` of them around the best prices."""
    first = -(-sample.low // row)
    end = (sample.low + len(sample.cells)) // row
    middle = (sample.bid + sample.ask) // 2 // row
    first = max(first, middle - max_rows // 2)
    end = min(end, first + max_rows)
    if end <= first:
        return Rows(first, np.zeros(0, dtype=np.uint32))
    part = sample.cells[first * row - sample.low : end * row - sample.low]
    sums = part.reshape(-1, row).sum(axis=1, dtype=np.uint64)
    return Rows(first, np.minimum(sums, MAX_QTY).astype(np.uint32))


class Heatmap:
    """The last hour of columns, oldest first."""

    def __init__(self, keep_seconds: int = KEEP_SECONDS) -> None:
        self.columns: deque[Column] = deque()
        self._keep_ms = keep_seconds * SECOND
        self._second: int | None = None  # the second now running

    @property
    def settled_ms(self) -> int:
        """No column before this time can still come."""
        return 0 if self._second is None else self._second * SECOND

    def ends_a_second(self, at_ms: int) -> bool:
        return self._second is not None and at_ms // SECOND > self._second

    def advance(self, at_ms: int, before: Sample | None) -> None:
        """An event of time `at_ms` came. `before` is the book up to that event: it is what rested
        at the end of every second that passed since the event before it. None when that is not
        proven, which leaves those seconds without a column."""
        now = at_ms // SECOND
        if self._second is not None and now <= self._second:
            return
        if self._second is not None and before is not None:
            oldest = now - self._keep_ms // SECOND
            for second in range(max(self._second, oldest), now):
                self.columns.append(Column(second * SECOND, before))
        self._second = now
        limit = now * SECOND - self._keep_ms
        while self.columns and self.columns[0].start_ms < limit:
            self.columns.popleft()

    def after(self, start_ms: int, limit: int) -> list[Column]:
        """Up to `limit` columns later than `start_ms`, oldest first."""
        found: list[Column] = []
        for column in reversed(self.columns):
            if column.start_ms <= start_ms:
                break
            found.append(column)
        return found[: -limit - 1 : -1]
