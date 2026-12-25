"""Raw events on disk: one Parquet file for each contract, kind and hour.

While an hour runs, its events go to a `.part` file (an Arrow stream) that is readable up to the
last write, whatever happens to the server. At the end of the hour it becomes one Parquet file,
under a temporary name first, so a file with its final name is always whole.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from app.orderflow.flow import HOUR
from app.orderflow.types import DepthSnapshot, DepthUpdate, InstrumentSpec, TradePrint

FORMAT_VERSION = 1
LEVELS = pa.list_(pa.int64())
END = b"\xff\xff\xff\xff\x00\x00\x00\x00"  # how a properly closed Arrow stream ends
Row = tuple[Any, ...]

# `seq` is the order of arrival over all three kinds of one recording.
_BOTH_SIDES = [
    ("bid_ticks", LEVELS),
    ("bid_steps", LEVELS),
    ("ask_ticks", LEVELS),
    ("ask_steps", LEVELS),
]
SCHEMAS: dict[str, pa.Schema] = {
    "depth": pa.schema(
        [
            ("seq", pa.int64()),
            ("first_id", pa.int64()),
            ("final_id", pa.int64()),
            ("prev_final_id", pa.int64()),
            ("exchange_ms", pa.int64()),
            ("received_ms", pa.int64()),
            *_BOTH_SIDES,
        ]
    ),
    "snapshot": pa.schema(
        [
            ("seq", pa.int64()),
            ("last_update_id", pa.int64()),
            ("exchange_ms", pa.int64()),
            ("received_ms", pa.int64()),
            ("bids_complete", pa.bool_()),
            ("asks_complete", pa.bool_()),
            *_BOTH_SIDES,
        ]
    ),
    "trade": pa.schema(
        [
            ("seq", pa.int64()),
            ("trade_id", pa.int64()),
            ("first_fill_id", pa.int64()),
            ("last_fill_id", pa.int64()),
            ("exchange_ms", pa.int64()),
            ("received_ms", pa.int64()),
            ("bought", pa.bool_()),  # by the aggressor
            ("price_ticks", pa.int64()),
            ("qty_steps", pa.int64()),
            ("normal_qty_steps", pa.int64()),
            ("backfilled", pa.bool_()),  # fetched later from the venue's history
        ]
    ),
}
# The columns that hold the smallest and the largest number of a row.
IDS = {
    "depth": ("first_id", "final_id"),
    "snapshot": ("last_update_id", "last_update_id"),
    "trade": ("trade_id", "trade_id"),
}


def _sides(bids: Any, asks: Any) -> Row:
    return (
        [price for price, _ in bids],
        [qty for _, qty in bids],
        [price for price, _ in asks],
        [qty for _, qty in asks],
    )


def depth_row(seq: int, x: DepthUpdate) -> Row:
    times = (x.exchange_ts_ms, x.received_ts_ms)
    return (seq, x.first_id, x.final_id, x.prev_final_id, *times, *_sides(x.bids, x.asks))


def snapshot_row(seq: int, x: DepthSnapshot) -> Row:
    head = (seq, x.last_update_id, x.exchange_ts_ms, x.received_ts_ms)
    return (*head, x.bids_complete, x.asks_complete, *_sides(x.bids, x.asks))


def trade_row(seq: int, x: TradePrint, backfilled: bool) -> Row:
    return (
        seq,
        x.trade_id,
        x.first_fill_id,
        x.last_fill_id,
        x.exchange_ts_ms,
        x.received_ts_ms,
        x.aggressor == "BUY",
        x.price,
        x.qty,
        x.normal_qty,
        backfilled,
    )


@dataclass(frozen=True)
class FileInfo:
    session_id: str
    kind: str
    path: str  # below the data folder
    first_ms: int
    last_ms: int
    first_id: int
    last_id: int
    rows: int
    bytes: int
    sha256: str
    complete: bool


class OpenFile:
    """The running hour of one kind."""

    def __init__(
        self, folder: Path, spec: InstrumentSpec, session_id: str, kind: str, hour_ms: int
    ) -> None:
        when = datetime.fromtimestamp(hour_ms / 1000, tz=UTC)
        name = f"{when:%H}-{kind}-{session_id[:12]}.part"
        self.kind, self.hour_ms = kind, hour_ms
        self._folder = folder
        self.path = folder / spec.venue / spec.symbol / f"{when:%Y-%m-%d}" / name
        self.path.parent.mkdir(parents=True, exist_ok=True)
        about = {
            "format_version": FORMAT_VERSION,
            "kind": kind,
            "session_id": session_id,
            "venue": spec.venue,
            "symbol": spec.symbol,
            "tick_size": str(spec.tick_size),
            "step_size": str(spec.step_size),
            "data_source": spec.data_source,
            "simulated": spec.simulated,
        }
        self._schema = SCHEMAS[kind].with_metadata({"orderflow": json.dumps(about)})
        self._sink = self.path.open("wb")
        self._writer = pa.ipc.new_stream(self._sink, self._schema)

    def write(self, rows: list[Row]) -> None:
        columns = [
            pa.array(values, type=field.type)
            for values, field in zip(zip(*rows, strict=True), self._schema, strict=True)
        ]
        self._writer.write_batch(pa.RecordBatch.from_arrays(columns, schema=self._schema))
        self._sink.flush()
        os.fsync(self._sink.fileno())

    def abandon(self) -> None:
        """Let go of the file as it is, for example on a full disk. It can be read later."""
        with contextlib.suppress(OSError):
            self._sink.close()

    def finish(self) -> FileInfo | None:
        self._writer.close()
        self._sink.close()
        return to_parquet(self._folder, self.path)


def _batches(path: Path) -> tuple[pa.Table | None, bool]:
    """What the stream holds, and whether it was closed properly."""
    with path.open("rb") as source:
        try:
            reader = pa.ipc.open_stream(source)
        except (pa.ArrowInvalid, EOFError):
            return None, False  # it ended before the first write
        found, whole = [], True
        while True:
            try:
                found.append(reader.read_next_batch())
            except StopIteration:
                break
            except (pa.ArrowInvalid, OSError, EOFError):
                whole = False  # cut in the middle of a write
                break
        source.seek(-len(END), os.SEEK_END)
        ended = source.read() == END
    return pa.Table.from_batches(found, schema=reader.schema), whole and ended


def to_parquet(folder: Path, part: Path) -> FileInfo | None:
    """Turn a `.part` file, whole or cut off, into its Parquet file. None: it held nothing."""
    table, whole = _batches(part)
    if table is None or table.num_rows == 0:
        part.unlink()
        return None
    about = json.loads(table.schema.metadata[b"orderflow"])
    kind = about["kind"]
    final, waiting = part.with_suffix(".parquet"), part.with_suffix(".tmp")
    pq.write_table(table.combine_chunks(), waiting, compression="zstd")
    with waiting.open("r+b") as written:  # Windows syncs only a file open for writing
        os.fsync(written.fileno())
        digest = hashlib.file_digest(written, "sha256").hexdigest()
    os.replace(waiting, final)
    part.unlink()
    first, last = IDS[kind]

    def ends(column: str) -> tuple[int, int]:
        found = pa.compute.min_max(table[column]).as_py()
        return found["min"], found["max"]

    first_ms, last_ms = ends("exchange_ms")
    return FileInfo(
        session_id=about["session_id"],
        kind=kind,
        path=final.relative_to(folder).as_posix(),
        first_ms=first_ms,
        last_ms=last_ms,
        first_id=ends(first)[0],
        last_id=ends(last)[1],
        rows=table.num_rows,
        bytes=final.stat().st_size,
        sha256=digest,
        complete=whole,
    )


def leftovers(folder: Path) -> Iterator[Path]:
    """Files a stopped server left open, after removing half-written Parquet files."""
    for half in folder.glob("*/*/*/*.tmp"):
        half.unlink()
    yield from sorted(folder.glob("*/*/*/*.part"))


class RawFiles:
    """The open files of one recording. Every call may touch the disk: use it in a thread."""

    def __init__(self, folder: Path, spec: InstrumentSpec, session_id: str) -> None:
        self._folder, self._spec, self._session_id = folder, spec, session_id
        self._open: dict[str, OpenFile] = {}
        self.finished: list[FileInfo] = []  # not yet in the index

    def write(self, kind: str, rows: list[Row], now_ms: int) -> None:
        hour = now_ms - now_ms % HOUR
        running = self._open.get(kind)
        # A clock that was set back keeps writing to the running file.
        if running is not None and hour > running.hour_ms:
            self._finish(kind)
            running = None
        if not rows:
            return
        if running is None:
            running = OpenFile(self._folder, self._spec, self._session_id, kind, hour)
            self._open[kind] = running
        running.write(rows)

    def _finish(self, kind: str) -> None:
        info = self._open.pop(kind).finish()
        if info is not None:
            self.finished.append(info)

    def close(self) -> None:
        for kind in list(self._open):
            self._finish(kind)

    def abandon(self) -> None:
        for running in self._open.values():
            running.abandon()
        self._open.clear()
