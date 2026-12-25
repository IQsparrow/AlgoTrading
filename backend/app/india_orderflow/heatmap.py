"""Visible resting quantity of one contract by second and price, from memory (IOF-015).

One column is the book at the end of one second, by our clock. It holds only the prices the feed
covered (from its deepest bid to its deepest ask): a price outside is *unknown*, a zero inside
means nothing rested there. A second without a usable book has no column. A second in which the
contract had been quiet for long keeps its column and says so.

Between two messages a book does not change, so columns are made when the next message comes or
when a screen asks, whichever is first; no timer runs.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from app.india_orderflow.book import Book
from app.orderflow.heatmap import MAX_QTY, MAX_SIDE_TICKS, SECOND, Column, Sample

KEEP_MINUTES = 60
# A column of 200 levels is some fifty times one of five, and up to twenty contracts are kept.
DEEP_LEVELS = 50
DEEP_KEEP_MINUTES = 15


def keep_minutes(levels: int) -> int:
    return KEEP_MINUTES if levels <= DEEP_LEVELS else DEEP_KEEP_MINUTES


@dataclass(frozen=True, slots=True)
class Second:
    column: Column
    last: int | None  # last traded price in ticks, as known at the end of the second
    stale: bool  # no message for so long that the book may be old


def take(book: Book) -> Sample | None:
    """The part of the book the feed covers, or None when it does not have both sides."""
    known = book.known_range()
    if known is None:
        return None
    bid, ask = max(book.bids), min(book.asks)
    low, high = max(known[0], bid - MAX_SIDE_TICKS), min(known[1], ask + MAX_SIDE_TICKS)
    cells = np.zeros(high - low + 1, dtype=np.uint32)
    for side in (book.bids, book.asks):
        for level in side.values():
            if low <= level.price <= high:
                cells[level.price - low] = min(level.qty, MAX_QTY)
    return Sample(low, cells, bid, ask)


class Heatmap:
    """The latest columns of one contract, oldest first."""

    def __init__(self, minutes: int = KEEP_MINUTES) -> None:
        self.minutes = minutes
        self.seconds: deque[Second] = deque()
        self._running: int | None = None  # the second that has not ended yet

    def settle(
        self,
        now_ms: int,
        book: Book,
        last: int | None,
        *,
        is_open: Callable[[int], bool],
        is_stale: Callable[[int], bool],
    ) -> None:
        """Adds the seconds that ended since the last call. `book` and `last` are what was known
        all that time: call this before a message is applied, never after. `is_open` and
        `is_stale` answer for the end of a second."""
        now = now_ms // SECOND
        since, self._running = self._running, max(now, self._running or 0)
        if since is None or now <= since:
            return
        oldest = now - self.minutes * 60
        sample = take(book)
        if sample is not None:
            for second in range(max(since, oldest), now):
                end = (second + 1) * SECOND
                if is_open(end):
                    column = Column(second * SECOND, sample)
                    self.seconds.append(Second(column, last, is_stale(end)))
        while self.seconds and self.seconds[0].column.start_ms < oldest * SECOND:
            self.seconds.popleft()

    def after(self, start_ms: int, limit: int) -> list[Second]:
        """Up to `limit` seconds later than `start_ms`, oldest first."""
        found: list[Second] = []
        for second in reversed(self.seconds):
            if second.column.start_ms <= start_ms:
                break
            found.append(second)
        return found[: -limit - 1 : -1]
