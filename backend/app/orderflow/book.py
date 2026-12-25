"""Local order book rebuilt from a snapshot and a stream of changes, with sequence checks.

The rules are the venue's documented ones for Binance USD-M futures, which the mock follows too:

1. Keep the stream's events while a snapshot is fetched.
2. Ignore events that end before the snapshot's update id.
3. The first event applied must span that id (first_id <= id <= final_id).
4. Every later event must name the one before it (prev_final_id), or the book is rebuilt.

A snapshot covers a limited price range. An order that rests outside it and never changes is not in
the book, so the book is proven inside that range only. `near_edge` asks for a newer snapshot before
the price gets there, `refresh` swaps it in without a pause, and a price that leaves the range drops
the book. The same swap checks our book against the venue's.

A book that is not proven correct is never shown as VALID.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from app.orderflow.types import DepthSnapshot, DepthUpdate, Level

MAX_BUFFER = 5000  # events kept while waiting for a snapshot
EDGE_SHARE = 4  # ask for a new snapshot when under a quarter of a side's known range is left

# kind, what happened, last id before the hole, first id after it
OnProblem = Callable[[str, str, int | None, int | None], None]


@dataclass(frozen=True)
class RefreshResult:
    status: str  # "done", "early" (the stream is behind the snapshot), "old" or "dropped"
    differences: int = 0  # levels that did not match the venue's, inside the range both know


class BookStatus(StrEnum):
    STOPPED = "STOPPED"
    CONNECTING = "CONNECTING"
    RESYNCING = "RESYNCING"
    GAP_DETECTED = "GAP_DETECTED"
    VALID = "VALID"
    STALE = "STALE"
    DISCONNECTED = "DISCONNECTED"


class OrderBook:
    def __init__(self) -> None:
        self.bids: dict[int, int] = {}
        self.asks: dict[int, int] = {}

    def clear(self) -> None:
        self.bids.clear()
        self.asks.clear()

    def apply(self, bids: tuple[Level, ...], asks: tuple[Level, ...]) -> None:
        for side, levels in ((self.bids, bids), (self.asks, asks)):
            for price, qty in levels:
                if qty == 0:
                    side.pop(price, None)  # removing a level we never held is normal
                else:
                    side[price] = qty

    @property
    def best_bid(self) -> int | None:
        return max(self.bids) if self.bids else None

    @property
    def best_ask(self) -> int | None:
        return min(self.asks) if self.asks else None

    def crossed(self) -> bool:
        bid, ask = self.best_bid, self.best_ask
        return bid is not None and ask is not None and bid >= ask

    def top(self, depth: int) -> tuple[list[Level], list[Level]]:
        """The `depth` best levels of each side, best first."""
        bids = sorted(self.bids.items(), reverse=True)[:depth]
        asks = sorted(self.asks.items())[:depth]
        return bids, asks


class BookBuilder:
    def __init__(self, max_buffer: int = MAX_BUFFER, on_problem: OnProblem | None = None) -> None:
        self.book = OrderBook()
        self._on_problem = on_problem
        self.known_low: int | None = None  # None: that side is known completely
        self.known_high: int | None = None
        self._span = (0, 0)  # width of each side's known range when it was loaded
        self._tail: deque[DepthUpdate] | None = None  # events since a refresh began
        self._tail_from = 0
        self._buffer: deque[DepthUpdate] = deque()
        self._max_buffer = max_buffer
        self._snapshot_id: int | None = None  # set while a snapshot is loaded
        self._last_id: int | None = None  # final id of the last event applied
        self._gap_seen = False
        self.last_applied_ms: int | None = None
        self.applied = 0
        self.ignored = 0  # old or repeated events
        self.gaps = 0
        self.crossed_books = 0
        self.snapshots = 0
        self.last_problem = ""

    @property
    def synced(self) -> bool:
        return self._snapshot_id is not None and self._last_id is not None

    @property
    def needs_snapshot(self) -> bool:
        """True once events are waiting and no snapshot is loaded (stream first, then snapshot)."""
        return self._snapshot_id is None and bool(self._buffer)

    def reset(self, reason: str = "") -> None:
        """Forget the book. The next events are buffered until a new snapshot."""
        self.book.clear()
        self._buffer.clear()
        self._snapshot_id = None
        self._last_id = None
        self.last_applied_ms = None
        self.last_problem = reason
        self._gap_seen = False
        self.known_low = self.known_high = None
        self._tail = None

    def _report(
        self, kind: str, detail: str, from_id: int | None = None, to_id: int | None = None
    ) -> None:
        if self._on_problem is not None:
            self._on_problem(kind, detail, from_id, to_id)

    def _load(self, book: OrderBook, snapshot: DepthSnapshot) -> None:
        """Put a snapshot into `book` and note how far it reaches."""
        book.apply(snapshot.bids, snapshot.asks)
        bids, asks = [p for p, _ in snapshot.bids], [p for p, _ in snapshot.asks]
        self.known_low = min(bids) if bids and not snapshot.bids_complete else None
        self.known_high = max(asks) if asks and not snapshot.asks_complete else None
        self._span = (max(bids) - min(bids) if bids else 0, max(asks) - min(asks) if asks else 0)

    def _outside(self) -> bool:
        """True when a best price may be missing: the price left the range we know."""
        bid, ask = self.book.best_bid, self.book.best_ask
        low, high = self.known_low, self.known_high
        return (low is not None and (bid is None or bid < low)) or (
            high is not None and (ask is None or ask > high)
        )

    @property
    def near_edge(self) -> bool:
        if not self.synced:
            return False
        bid, ask = self.book.best_bid, self.book.best_ask
        low, high = self.known_low, self.known_high
        return (
            low is not None and bid is not None and (bid - low) * EDGE_SHARE < self._span[0]
        ) or (high is not None and ask is not None and (high - ask) * EDGE_SHARE < self._span[1])

    def begin_refresh(self) -> bool:
        """Call before fetching the snapshot for `refresh`. False while there is no proven book."""
        if not self.synced or self._last_id is None:
            return False
        self._tail, self._tail_from = deque(), self._last_id
        return True

    def cancel_refresh(self) -> None:
        self._tail = None

    def refresh(self, snapshot: DepthSnapshot) -> RefreshResult:
        """Swap in a newer snapshot in one step. On "early", call again after more events."""
        if self._tail is None or not self.synced or self._last_id is None:
            return RefreshResult("dropped")
        if snapshot.last_update_id < self._tail_from:
            return RefreshResult("old")
        if snapshot.last_update_id > self._last_id:
            return RefreshResult("early")
        tail, self._tail = self._tail, None
        old, old_low, old_high = self.book, self.known_low, self.known_high
        fresh = OrderBook()
        self._load(fresh, snapshot)
        for update in tail:
            if update.final_id > snapshot.last_update_id:
                fresh.apply(update.bids, update.asks)
        self.book = fresh
        self._snapshot_id = snapshot.last_update_id
        self.snapshots += 1
        low = max((p for p in (old_low, self.known_low) if p is not None), default=None)
        high = min((p for p in (old_high, self.known_high) if p is not None), default=None)
        differences = _differences(old.bids, fresh.bids, low, None)
        differences += _differences(old.asks, fresh.asks, None, high)
        if self._outside():
            self._drop("out_of_range", "the price left the range of the last snapshot")
        return RefreshResult("done", differences)

    def _drop(self, kind: str, reason: str) -> None:
        self._report(kind, reason)
        self.reset(reason)
        self._gap_seen = True

    def status(self, now_ms: int, stale_after_ms: int) -> BookStatus:
        if not self.synced:
            return BookStatus.GAP_DETECTED if self._gap_seen else BookStatus.RESYNCING
        if self.last_applied_ms is None or now_ms - self.last_applied_ms > stale_after_ms:
            return BookStatus.STALE
        return BookStatus.VALID

    def on_update(self, update: DepthUpdate) -> None:
        if self._snapshot_id is None:
            if len(self._buffer) >= self._max_buffer:
                # The oldest events are needed to join a snapshot, so start the buffer again.
                self._buffer.clear()
                self.last_problem = "too many events waited for a snapshot"
                self._report("buffer", self.last_problem)
            self._buffer.append(update)
            return
        self._apply(update)

    def on_snapshot(self, snapshot: DepthSnapshot) -> bool:
        """Load a snapshot and replay the buffer. False when the snapshot is older than the
        buffered events, so it cannot be joined to them and a newer one is needed."""
        waiting = [u for u in self._buffer if u.final_id >= snapshot.last_update_id]
        if waiting and waiting[0].first_id > snapshot.last_update_id:
            self.last_problem = "snapshot older than the stream; fetching a newer one"
            return False
        self._buffer.clear()
        self.book.clear()
        self._load(self.book, snapshot)
        self._snapshot_id = snapshot.last_update_id
        self._last_id = None
        self._gap_seen = False
        self.snapshots += 1
        for update in waiting:
            if self._snapshot_id is None:  # a gap inside the buffer: keep the rest for next time
                self._buffer.append(update)
            else:
                self._apply(update)
        return True

    def _gap(self, update: DepthUpdate, reason: str) -> None:
        self.gaps += 1
        self._report("gap", reason, self._last_id or self._snapshot_id, update.first_id)
        self.reset(reason)
        self._gap_seen = True
        self._buffer.append(update)

    def _apply(self, update: DepthUpdate) -> None:
        assert self._snapshot_id is not None
        if self._last_id is None:
            if update.final_id < self._snapshot_id:
                self.ignored += 1
                return
            if update.first_id > self._snapshot_id:
                self._gap(update, "events are missing between the snapshot and the stream")
                return
        else:
            if update.final_id <= self._last_id:
                self.ignored += 1
                return
            if update.prev_final_id != self._last_id:
                self._gap(update, "an event is missing from the stream")
                return
        self.book.apply(update.bids, update.asks)
        if self.book.crossed():
            self.crossed_books += 1
            self._drop("crossed", "the book crossed (best bid at or above best ask)")
            return
        if self._outside():
            self._drop("out_of_range", "the price left the range of the last snapshot")
            return
        if self._tail is not None:
            if len(self._tail) >= self._max_buffer:
                self._tail = None  # the refresh took too long; it starts again
            else:
                self._tail.append(update)
        self._last_id = update.final_id
        self.last_applied_ms = update.received_ts_ms
        self.applied += 1
        self.last_problem = ""


def _differences(
    ours: dict[int, int], theirs: dict[int, int], low: int | None, high: int | None
) -> int:
    """Levels that are not the same in both, between `low` and `high`."""
    return sum(
        1
        for price in ours.keys() | theirs.keys()
        if (low is None or price >= low)
        and (high is None or price <= high)
        and ours.get(price) != theirs.get(price)
    )
