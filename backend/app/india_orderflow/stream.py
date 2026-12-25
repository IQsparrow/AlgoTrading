"""What one browser is sent of a live Indian screen: the whole ladder whenever it changed, or the
seconds of the heatmap it does not have yet.

Nothing is queued for a browser. Each message is made when the last one has gone out, so a slow
browser gets fewer messages and never holds up the feed.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import astuple, dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, ClassVar, Literal

from app.india_orderflow import dom
from app.india_orderflow.book import Book
from app.india_orderflow.collector import Collector, Line
from app.india_orderflow.events import Contract, Quality
from app.india_orderflow.heatmap import Second
from app.orderflow.stream import PART_COLUMNS, column_view

RowSize = Literal[1, 2, 5, 10, 20, 50, 100]
MAX_HALF = 100
IMBALANCE_LEVELS = (1, 5, 10, 20, 50)
STOPPED = "STOPPED"
# With these the levels are shown. A stale book is shown too, with its label: a quiet option can
# go long without a message.
SHOWN = frozenset({Quality.VERIFIED, Quality.PROVIDER_AGGREGATED, Quality.PARTIAL, Quality.STALE})


class Stream(ABC):
    """One subscription. `next` gives the message to send now, or None when nothing changed."""

    channel: ClassVar[str]
    whole: ClassVar[bool] = True  # each message is the whole picture, not only what is new

    def __init__(self, instrument_id: str, collector: Callable[[], Collector | None]) -> None:
        self.instrument_id = instrument_id
        self._collector = collector
        self._line: Line | None = None  # the line this browser's place belongs to
        self._told: tuple[Any, ...] | None = None
        self._seq = 0

    def next(self) -> dict[str, Any] | None:
        source = self._collector()
        line = None if source is None else source.lines.get(self.instrument_id)
        if source is None or line is None or line.contract.kind == "INDEX":
            self._line = None
            reason = "" if source is None else "This contract is not on the feed."
            return self._message(STOPPED, reason, None, {}, None)
        if line is not self._line:  # a new feed, or a new depth: begin again
            self._line = line
            self._begin(line, source.now_ms())
        quality, reason = source.quality_of(line, source.now_ms())
        about = {
            "provider": source.capabilities.provider,
            "simulated": source.capabilities.simulated,
        }
        shown = quality in SHOWN
        data = self._read(source, line, shown)
        return self._message(
            quality.value, reason, _best(line.book) if shown else None, about, data
        )

    @abstractmethod
    def _begin(self, line: Line, now_ms: int) -> None:
        """A new feed: forget what was sent."""

    @abstractmethod
    def _read(self, source: Collector, line: Line, shown: bool) -> dict[str, Any]:
        """What this browser gets now. `shown`: the book may be shown."""

    def _message(
        self,
        status: str,
        reason: str,
        best: list[int | None] | None,
        about: dict[str, Any],
        data: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        told = (status, reason, best, data if self.whole else None)
        if told == self._told and (self.whole or not data):
            return None
        first, self._told = self._told is None, told
        self._seq += 1
        return {
            "channel": self.channel,
            "type": "snapshot" if first else "update",
            "seq": self._seq,
            "instrument_id": self.instrument_id,
            "mode": "LIVE",
            **about,
            "status": status,
            "reason": reason,
            "best": best,
            "data": data or {},
        }


@dataclass(frozen=True)
class DomRequest:
    instrument_id: str
    row: int = 1  # price ticks in one row
    half: int = 15  # rows on each side of the middle


class DomStream(Stream):
    """The rows stay where they are until the price has gone half the way to an end, so that the
    numbers can be read."""

    channel = "dom"

    def __init__(self, request: DomRequest, collector: Callable[[], Collector | None]) -> None:
        super().__init__(request.instrument_id, collector)
        self.request = request
        self._centre: int | None = None

    def _begin(self, line: Line, now_ms: int) -> None:
        self._centre = None

    def _read(self, source: Collector, line: Line, shown: bool) -> dict[str, Any]:
        data = self._ladder(line) if shown else {"rows": None, "imbalance": [], "figures": None}
        return data | _trading(line)

    def _ladder(self, line: Line) -> dict[str, Any]:
        request, book = self.request, line.book
        middle = dom.middle_row(book, request.row)
        if middle is None:
            return {"rows": None, "imbalance": [], "figures": None}
        if self._centre is None or abs(middle - self._centre) * 2 > request.half:
            self._centre = middle
        rows = dom.ladder(book, self._centre, request.half, request.row)
        counts = [n for n in IMBALANCE_LEVELS if n <= line.mode.levels]
        ratios = [(n, dom.imbalance(book, n)) for n in counts]
        return {
            "rows": [astuple(row) for row in rows],
            "imbalance": [(n, None if ratio is None else str(ratio)) for n, ratio in ratios],
            "figures": _figures(book, line.contract),
        }


@dataclass(frozen=True)
class HeatmapRequest:
    instrument_id: str
    row: int = 1
    minutes: int = 15


class HeatmapStream(Stream):
    """The loaded minutes in parts, then each second once it has ended."""

    channel = "heatmap"
    whole = False

    def __init__(self, request: HeatmapRequest, collector: Callable[[], Collector | None]) -> None:
        super().__init__(request.instrument_id, collector)
        self.request = request
        self._sent_ms = 0  # start of the last second sent
        self._loading = self._first = True

    def _begin(self, line: Line, now_ms: int) -> None:
        self._sent_ms = now_ms - self.request.minutes * 60_000
        self._loading = self._first = True

    def _read(self, source: Collector, line: Line, shown: bool) -> dict[str, Any]:
        source.settle(line, source.now_ms())
        seconds = line.heat.after(self._sent_ms, PART_COLUMNS)
        data: dict[str, Any] = {}
        if seconds:
            self._sent_ms = seconds[-1].column.start_ms
            data["columns"] = [second_view(second, self.request.row) for second in seconds]
        if self._loading:
            data["first"], data["last"] = self._first, len(seconds) < PART_COLUMNS
            self._loading, self._first = not data["last"], False
        return data


def second_view(second: Second, row: int) -> dict[str, Any]:
    return {**column_view(second.column, row), "last": second.last, "stale": second.stale}


def _best(book: Book) -> list[int | None]:
    """Best bid and ask in ticks; None for a side without orders."""
    return [max(book.bids, default=None), min(book.asks, default=None)]


def _trading(line: Line) -> dict[str, Any]:
    """The latest prices and the provider's own totals. What was not sent is None."""
    tick, contract = line.tick, line.contract
    times = [ms for ms in (line.book.bid_ms, line.book.ask_ms) if ms is not None]
    return {
        "book_ms": max(times, default=None),
        "last": None if tick is None else tick.last_price,
        "last_qty": None if tick is None else tick.last_qty,
        "last_ms": None if tick is None else tick.exchange_ms,
        "day_volume": None if tick is None else tick.day_volume,
        "open_interest": None if tick is None else tick.open_interest,
        "total_buy_qty": None if tick is None else tick.total_buy_qty,
        "total_sell_qty": None if tick is None else tick.total_sell_qty,
        "tick_size": str(contract.tick_size),
        "lot_size": contract.lot_size,
        "levels": line.mode.levels,
    }


def _figures(book: Book, contract: Contract) -> dict[str, Any] | None:
    found = book.figures()
    if found is None:
        return None
    places = max(0, -int(contract.tick_size.normalize().as_tuple().exponent)) + 1

    def price(ticks: Decimal) -> str:  # one decimal more than a price: the mid can be half a tick
        return str((ticks * contract.tick_size).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP))

    return {
        "spread": contract.price_text(found.spread),
        "bid_qty": found.bid_qty,
        "ask_qty": found.ask_qty,
        "mid": price(found.mid),
        "microprice": price(found.microprice),
        "weighted_mid": price(found.weighted_mid),
        "ratio": None if found.ratio is None else f"{found.ratio:.2f}",
        "imbalance": f"{round(found.imbalance, 2) + 0:.2f}",
    }
