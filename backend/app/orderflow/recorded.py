"""Recorded events read back from the files, in the order in which they arrived."""

from __future__ import annotations

import heapq
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from operator import itemgetter
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import OfFile, OfQualityEvent, OfRecording
from app.orderflow.flow import DAY, HOUR
from app.orderflow.types import DepthSnapshot, DepthUpdate, Level, TradePrint

# Faults after which the collector forgot its book and connected again.
OUTAGES = ("disconnect", "rate_limited", "invalid", "failed")
WARM_BOOK_MS = HOUR  # what the heatmap keeps in memory
WARM_TRADES_MS = 6 * HOUR  # and at least since 00:00 UTC, for the session CVD
JOIN_MS = 30_000  # changes before a snapshot that may be needed to join it to the stream
SAME_SPAN_MS = 10_000
BATCH = 512

# Kinds of an event beside "depth", "snapshot", "trade" and "backfilled" (with its object):
#   part    a recording begins; (number, time) of the last trade before it when that is known
#   renew   a snapshot that proves the running book is on its way
#   outage  the feed was down from here; why
#   end     the recording ended; why
Event = tuple[int, str, Any]  # arrival time, kind, content


@dataclass(frozen=True)
class RecordedFile:
    path: Path
    first_ms: int
    last_ms: int


@dataclass(frozen=True)
class Part:
    """One recording."""

    session_id: str
    files: dict[str, list[RecordedFile]]
    outages: list[tuple[int, str]]
    before: tuple[int, int] | None  # number and time of the last trade of an earlier recording
    end_reason: str

    @property
    def first_ms(self) -> int:
        return min(f.first_ms for files in self.files.values() for f in files)

    @property
    def last_ms(self) -> int:
        return max(f.last_ms for files in self.files.values() for f in files)

    def spans(self) -> list[tuple[int, int]]:
        """When the book was recorded. A deleted file leaves a space."""
        out: list[tuple[int, int]] = []
        for file in self.files.get("depth", []):
            if out and file.first_ms - out[-1][1] <= SAME_SPAN_MS:
                out[-1] = (out[-1][0], file.last_ms)
            else:
                out.append((file.first_ms, file.last_ms))
        return out


def parts(
    db: Session, folder: Path, instrument: str, start_ms: int = 0, end_ms: int | None = None
) -> list[Part]:
    """Recordings with finished files that touch the range, oldest first."""
    query = (
        select(OfFile, OfRecording.end_reason)
        .join(OfRecording, OfRecording.id == OfFile.session_id)
        .where(OfRecording.instrument_id == instrument, OfFile.last_ms >= start_ms)
        .order_by(OfRecording.started_at, OfFile.first_ms, OfFile.first_id)
    )
    if end_ms is not None:
        query = query.where(OfFile.first_ms <= end_ms)
    found: dict[str, tuple[dict[str, list[RecordedFile]], str]] = {}
    for row, reason in db.execute(query):
        path = folder / row.path
        if path.is_file():
            files, _ = found.setdefault(row.session_id, ({}, reason))
            files.setdefault(row.kind, []).append(RecordedFile(path, row.first_ms, row.last_ms))
    faults: dict[str, list[OfQualityEvent]] = {}
    for fault in db.scalars(
        select(OfQualityEvent)
        .where(
            OfQualityEvent.session_id.in_(found),
            OfQualityEvent.kind.in_((*OUTAGES, "trades_missing")),
        )
        .order_by(OfQualityEvent.number)
    ):
        faults.setdefault(fault.session_id, []).append(fault)
    out = []
    for session_id, (files, reason) in found.items():
        mine = faults.get(session_id, [])
        outages = sorted((f.started_ms, f.detail) for f in mine if f.kind in OUTAGES)
        part = Part(session_id, files, outages, None, reason)
        lost = next((f for f in mine if f.kind == "trades_missing"), None)
        if lost is not None and lost.from_id is not None and lost.started_ms < part.first_ms:
            part = Part(session_id, files, outages, (lost.from_id, lost.started_ms), reason)
        out.append(part)
    return out


def _levels(ticks: list[int], steps: list[int]) -> tuple[Level, ...]:
    return tuple(zip(ticks, steps, strict=True))


def _depth(x: dict[str, Any]) -> DepthUpdate:
    return DepthUpdate(
        first_id=x["first_id"],
        final_id=x["final_id"],
        prev_final_id=x["prev_final_id"],
        bids=_levels(x["bid_ticks"], x["bid_steps"]),
        asks=_levels(x["ask_ticks"], x["ask_steps"]),
        exchange_ts_ms=x["exchange_ms"],
        received_ts_ms=x["received_ms"],
    )


def _snapshot(x: dict[str, Any]) -> DepthSnapshot:
    return DepthSnapshot(
        last_update_id=x["last_update_id"],
        bids=_levels(x["bid_ticks"], x["bid_steps"]),
        asks=_levels(x["ask_ticks"], x["ask_steps"]),
        exchange_ts_ms=x["exchange_ms"],
        received_ts_ms=x["received_ms"],
        bids_complete=x["bids_complete"],
        asks_complete=x["asks_complete"],
    )


def trade_print(x: dict[str, Any]) -> TradePrint:
    return TradePrint(
        trade_id=x["trade_id"],
        price=x["price_ticks"],
        qty=x["qty_steps"],
        normal_qty=x["normal_qty_steps"],
        aggressor="BUY" if x["bought"] else "SELL",
        exchange_ts_ms=x["exchange_ms"],
        received_ts_ms=x["received_ms"],
        source_event="recorded",
        first_fill_id=x["first_fill_id"],
        last_fill_id=x["last_fill_id"],
    )


READ: dict[str, Callable[[dict[str, Any]], Any]] = {
    "depth": _depth,
    "snapshot": _snapshot,
    "trade": trade_print,
}


def _rows(files: Iterable[RecordedFile], kind: str, from_ms: int) -> Iterator[tuple[int, Event]]:
    """(order of arrival, event) of the rows that arrived from `from_ms` on."""
    read = READ[kind]
    for file in files:
        # Files are listed by the venue's time; the arrival can be a little later.
        if file.last_ms < from_ms - 2 * JOIN_MS and kind != "trade":
            continue
        with pq.ParquetFile(file.path) as source:
            for batch in source.iter_batches(BATCH):
                arrived = batch.column("received_ms")
                if pc.max(arrived).as_py() < from_ms:
                    continue
                if pc.min(arrived).as_py() < from_ms:
                    batch = batch.filter(pc.greater_equal(arrived, from_ms))
                for x in batch.to_pylist():
                    name = "backfilled" if x.get("backfilled") else kind
                    yield x["seq"], (x["received_ms"], name, read(x))


def _snapshots(files: Iterable[RecordedFile]) -> list[tuple[int, int]]:
    """Arrival and number of every snapshot of a recording, in order."""
    out: list[tuple[int, int]] = []
    for file in files:
        table = pq.read_table(file.path, columns=["received_ms", "last_update_id"])
        out += zip(*(c.to_pylist() for c in table.columns), strict=True)
    return out


def _part_events(part: Part, book_from: int, trades_from: int) -> Iterator[Event]:
    whole = part.first_ms >= trades_from
    yield max(trades_from, part.first_ms), "part", part.before if whole else None
    streams = []
    coming: deque[int] = deque()
    if part.files.get("trade"):
        streams.append(_rows(part.files["trade"], "trade", trades_from))
    if part.last_ms >= book_from:
        snapshots = _snapshots(part.files.get("snapshot", []))
        begin = max((at for at, _ in snapshots if at <= book_from), default=0) - JOIN_MS
        coming.extend(number for at, number in snapshots if at >= begin)
        streams.append(_rows(part.files.get("depth", []), "depth", begin))
        streams.append(_rows(part.files.get("snapshot", []), "snapshot", begin))
    outages = deque(part.outages)
    announced, last_ms = False, part.first_ms
    for _, event in heapq.merge(*streams, key=itemgetter(0)):
        at, kind, content = event
        while outages and at > outages[0][0]:
            yield outages[0][0], "outage", outages.popleft()[1]
        if coming and not announced:
            # The book keeps the changes from here on, to put them on top of the snapshot.
            if kind == "snapshot" or (kind == "depth" and content.final_id > coming[0]):
                yield at, "renew", None
                announced = True
        if kind == "snapshot":
            coming.popleft()
            announced = False
        last_ms = max(last_ms, at)
        yield event
    for at, reason in outages:
        yield max(at, last_ms), "outage", reason
    yield last_ms + 1, "end", part.end_reason  # its last moment is still a whole one


def events(found: list[Part], at_ms: int) -> Iterator[Event]:
    """Everything needed to know the state at `at_ms`, and all that came after it.

    The book begins an hour earlier, at a snapshot; trades some hours earlier."""
    trades_from = min(at_ms - at_ms % DAY, at_ms - WARM_TRADES_MS)
    book_from = at_ms - WARM_BOOK_MS
    for part in found:
        if part.last_ms >= trades_from:
            yield from _part_events(part, book_from, trades_from)
