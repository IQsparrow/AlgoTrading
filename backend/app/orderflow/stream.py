"""What one browser is sent of a live screen: everything at first, then only what is new.

Nothing is queued for a browser. Each message is made when the last one has gone out, from where
that browser had got to, so a slow one gets fewer messages and never holds up the book.
"""

from __future__ import annotations

import base64
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from itertools import islice
from typing import Any, ClassVar, Literal

from app.orderflow import dom
from app.orderflow.book import BookStatus
from app.orderflow.collector import Collector, iso
from app.orderflow.flow import MINUTE
from app.orderflow.footprint import FootBar, Head
from app.orderflow.heatmap import KEEP_SECONDS, SECOND, Column, rows
from app.orderflow.types import InstrumentSpec, TradePrint

PART_COLUMNS = 60  # columns in one message
PART_TRADES = 1_000
PART_ROWS = 2_000  # footprint rows in one message, and at least one bar
MAX_ROWS = 800  # price rows in one column, around the best prices of its second
MAX_MINUTES = KEEP_SECONDS // 60
IMBALANCE_LEVELS = (5, 10, 20)

Kind = Literal["snapshot", "update"]


class Stream(ABC):
    """One subscription. `next` gives the message to send now, or None when nothing changed."""

    channel: ClassVar[str]

    mode = "LIVE"  # or "REPLAY": set once, when a browser subscribes

    def __init__(self, instrument_id: str, collector: Callable[[], Collector | None]) -> None:
        self.instrument_id = instrument_id
        self._collector = collector
        self._source: Collector | None = None  # the collector this browser's place belongs to
        self._seq = 0
        self._told: tuple[Any, ...] | None = None

    def next(self) -> dict[str, Any] | None:
        source = self._collector()
        spec = None if source is None else source.instrument
        if source is None or spec is None or spec.instrument_id != self.instrument_id:
            self._source = None
            return self._message("update", BookStatus.STOPPED.value, "", None, None, {})
        if source is not self._source:  # a restarted feed: begin again
            self._source = source
            self._begin(source, spec)
        kind, data = self._read(source, spec)
        book = source.builder.book
        best = (book.best_bid, book.best_ask) if source.builder.synced else (None, None)
        reason = source.last_error or source.builder.last_problem
        about = {"source": spec.data_source, "simulated": spec.simulated}
        return self._message(kind, source.status().value, reason, best, about, data)

    @abstractmethod
    def _begin(self, source: Collector, spec: InstrumentSpec) -> None:
        """A new feed: forget what was sent."""

    @abstractmethod
    def _read(self, source: Collector, spec: InstrumentSpec) -> tuple[Kind, dict[str, Any]]:
        """What this browser does not have yet; empty when that is nothing."""

    def _message(
        self,
        kind: Kind,
        status: str,
        reason: str,
        best: tuple[int | None, int | None] | None,
        about: dict[str, Any] | None,
        data: dict[str, Any],
    ) -> dict[str, Any] | None:
        told = (status, reason, best)
        if not data and told == self._told:
            return None
        self._told = told
        self._seq += 1
        return {
            "channel": self.channel,
            "type": kind,
            "seq": self._seq,
            "instrument_id": self.instrument_id,
            "mode": self.mode,
            **(about or {}),
            "status": status,
            "reason": reason,
            "ts": None if self._source is None else iso(self._source.venue_now()),
            "best": None if best is None or None in best else list(best),
            "data": data,
        }


# --- heatmap --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class HeatmapRequest:
    instrument_id: str
    row: int = 5  # price ticks in one row
    minutes: int = 15


class HeatmapStream(Stream):
    channel = "heatmap"

    def __init__(self, request: HeatmapRequest, collector: Callable[[], Collector | None]) -> None:
        super().__init__(request.instrument_id, collector)
        self.request = request
        self._column = -1
        self._trade = 0  # trades sent or passed, counted since the feed began
        self._snapshot = True
        self._first_part = True

    def _begin(self, source: Collector, spec: InstrumentSpec) -> None:
        self._column = source.venue_now() - self.request.minutes * 60 * SECOND
        self._trade = 0
        self._snapshot = self._first_part = True

    def _read(self, source: Collector, spec: InstrumentSpec) -> tuple[Kind, dict[str, Any]]:
        columns = source.heat.after(self._column, PART_COLUMNS)
        if columns:
            self._column = columns[-1].start_ms
        trades = self._new_trades(source)
        data: dict[str, Any] = {}
        if self._first_part:
            data = {
                "row": self.request.row,
                "minutes": self.request.minutes,
                "tick_size": str(spec.tick_size),
                "step_size": str(spec.step_size),
            }
        if columns:
            data["columns"] = [column_view(c, self.request.row) for c in columns]
        if trades:
            data["trades"] = [
                [t.trade_id, t.exchange_ts_ms, t.price, t.qty, 1 if t.aggressor == "BUY" else -1]
                for t in trades
            ]
        kind: Kind = "snapshot" if self._snapshot else "update"
        if self._snapshot:
            done = len(columns) < PART_COLUMNS and len(trades) < PART_TRADES
            data["first"], data["last"] = self._first_part, done
            self._first_part, self._snapshot = False, not done
        return kind, data

    def _new_trades(self, source: Collector) -> list[TradePrint]:
        """The next trades in the order they came, so one that came late is sent too."""
        kept, total = source.flow.trades, source.flow.count
        start = max(self._trade, total - len(kept))  # older ones are no longer in memory
        if start >= total:
            return []
        skip = start - (total - len(kept))
        found = list(islice(kept, skip, skip + PART_TRADES))
        self._trade = start + len(found)
        return found


def column_view(column: Column, row: int) -> dict[str, Any]:
    """Cells are whole lot steps, 32-bit little-endian. Rows that are not listed are unknown."""
    found = rows(column.sample, row, MAX_ROWS)
    return {
        "t": column.start_ms,
        "first": found.first,
        "bid": column.sample.bid,
        "ask": column.sample.ask,
        "cells": base64.b64encode(found.cells.astype("<u4").tobytes()).decode("ascii"),
    }


# --- footprint ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FootprintRequest:
    instrument_id: str
    interval_ms: int = MINUTE
    row: int = 10
    bars: int = 30
    ratio: int = 3
    min_qty: Decimal = Decimal(0)  # an imbalance below this is not marked


class FootprintStream(Stream):
    """Whole bars. A bar is sent again when a trade joined it or when its state changed."""

    channel = "footprint"

    def __init__(
        self, request: FootprintRequest, collector: Callable[[], Collector | None]
    ) -> None:
        super().__init__(request.instrument_id, collector)
        self.request = request
        self._least = 0
        self._sent: dict[int, Head] = {}
        self._looked: tuple[int, ...] | None = None  # what the bars were last built from
        self._snapshot = True
        self._first_part = True

    def _begin(self, source: Collector, spec: InstrumentSpec) -> None:
        steps = self.request.min_qty / spec.step_size
        self._least = int(steps.to_integral_value(ROUND_CEILING))
        self._sent, self._looked = {}, None
        self._snapshot = self._first_part = True

    def _read(self, source: Collector, spec: InstrumentSpec) -> tuple[Kind, dict[str, Any]]:
        request, now, foot = self.request, source.venue_now(), source.footprint
        looked = (foot.count, foot.flow.missing, foot.flow.complete, now // request.interval_ms)
        if not self._snapshot and looked == self._looked:
            return "update", {}
        heads = foot.heads(request.interval_ms, request.bars, now)
        self._sent = {h.start_ms: self._sent[h.start_ms] for h in heads if h.start_ms in self._sent}
        bars: list[dict[str, Any]] = []
        room, done = PART_ROWS, True
        for head in heads:
            if self._sent.get(head.start_ms) == head:
                continue
            if room <= 0:
                done = False
                break
            bar = foot.bar(
                head.start_ms, request.interval_ms, request.row, request.ratio, self._least
            )
            bars.append(_bar(bar, head))
            self._sent[head.start_ms] = head
            room -= len(bar.rows)
        self._looked = looked if done else None
        data: dict[str, Any] = {"bars": bars} if bars else {}
        kind: Kind = "snapshot" if self._snapshot else "update"
        if self._snapshot:
            data["first"], data["last"] = self._first_part, done
            self._first_part, self._snapshot = False, not done
        return kind, data


def _bar(found: FootBar, head: Head) -> dict[str, Any]:
    """Prices in ticks and quantities in lot steps. A row that is not listed had no trade."""
    bar = found.bar
    return {
        "t": head.start_ms,
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "buy": bar.buy,
        "sell": bar.sell,
        "trades": bar.trades,
        "poc": found.poc,
        "complete": head.complete,
        "forming": head.forming,
        "rows": [[r.row, r.buy, r.sell, r.marks] for r in found.rows],
    }


# --- ladder ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DomRequest:
    instrument_id: str
    row: int = 1
    half: int = 15  # rows on each side of the middle
    minutes: int = 15  # traded quantities cover this long


class DomStream(Stream):
    """The whole ladder, each time anything in it changed. The rows stay where they are until the
    price has gone half the way to an end, so that the numbers can be read."""

    channel = "dom"

    def __init__(self, request: DomRequest, collector: Callable[[], Collector | None]) -> None:
        super().__init__(request.instrument_id, collector)
        self.request = request
        self._centre: int | None = None
        self._last: dict[str, Any] | None = None

    def _begin(self, source: Collector, spec: InstrumentSpec) -> None:
        self._centre = self._last = None

    def _read(self, source: Collector, spec: InstrumentSpec) -> tuple[Kind, dict[str, Any]]:
        data = self._ladder(source)
        if data == self._last:
            return "update", {}
        kind: Kind = "snapshot" if self._last is None else "update"
        self._last = data
        return kind, data

    def _ladder(self, source: Collector) -> dict[str, Any]:
        request, builder = self.request, source.builder
        middle = dom.middle_row(builder, request.row)
        if middle is None:  # no proven book: no quantities, and nothing old in their place
            return {"rows": None, "imbalance": [], "traded_since": None, "traded_complete": False}
        if self._centre is None or abs(middle - self._centre) * 2 > request.half:
            self._centre = middle
        now = source.venue_now()
        since = (now // MINUTE - request.minutes + 1) * MINUTE
        found = dom.ladder(
            builder,
            source.footprint.traded(since, request.row),
            self._centre,
            request.half,
            request.row,
        )
        ratios = [(n, dom.imbalance(builder, n)) for n in IMBALANCE_LEVELS]
        return {
            "rows": [[r.row, r.bid, r.ask, r.buy, r.sell] for r in found],
            "imbalance": [[n, None if ratio is None else str(ratio)] for n, ratio in ratios],
            "traded_since": since,
            "traded_complete": source.flow.covers(since, now),
        }
