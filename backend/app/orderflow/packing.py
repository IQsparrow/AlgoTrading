"""One minute of the heatmap and of the footprint as bytes, small enough for a database row.

A second holds thousands of prices, so a row for each price and second would be tens of millions of
rows a day. Neighbouring seconds are nearly the same: only their differences are packed.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from app.orderflow.heatmap import MAX_QTY, Column, Sample

Levels = dict[int, tuple[int, int]]  # price tick: (bought, sold)


def pack_levels(levels: dict[int, list[int]]) -> bytes:
    table = [(tick, buy, sell) for tick, (buy, sell) in sorted(levels.items())]
    return np.array(table, dtype="<i8").tobytes()


def unpack_levels(data: bytes) -> Levels:
    table = np.frombuffer(data, dtype="<i8").reshape(-1, 3)
    return {int(tick): (int(buy), int(sell)) for tick, buy, sell in table}


def _save(**arrays: NDArray[Any]) -> bytes:
    out = io.BytesIO()
    np.savez_compressed(out, **arrays)  # type: ignore[arg-type]
    return out.getvalue()


def _matrix(columns: list[Column]) -> tuple[int, NDArray[np.uint32], NDArray[np.bool_]]:
    """All columns on one price axis, and where each of them was known."""
    low = min(c.sample.low for c in columns)
    high = max(c.sample.low + len(c.sample.cells) for c in columns)
    cells = np.zeros((len(columns), high - low), dtype=np.uint32)
    known = np.zeros(cells.shape, dtype=np.bool_)
    for i, column in enumerate(columns):
        at = column.sample.low - low
        cells[i, at : at + len(column.sample.cells)] = column.sample.cells
        known[i, at : at + len(column.sample.cells)] = True
    return low, cells, known


def pack_seconds(columns: list[Column]) -> bytes:
    low, cells, _ = _matrix(columns)
    changes = cells.copy()
    changes[1:] -= cells[:-1]  # wraps around, and back again when added up
    return _save(
        start=np.array([c.start_ms for c in columns], dtype=np.int64),
        low=np.array([c.sample.low for c in columns], dtype=np.int64),
        size=np.array([len(c.sample.cells) for c in columns], dtype=np.int32),
        bid=np.array([c.sample.bid for c in columns], dtype=np.int64),
        ask=np.array([c.sample.ask for c in columns], dtype=np.int64),
        origin=np.array(low, dtype=np.int64),
        changes=changes.T,  # one price through time compresses best
    )


def unpack_seconds(data: bytes) -> list[Column]:
    with np.load(io.BytesIO(data), allow_pickle=False) as saved:
        cells = np.cumsum(saved["changes"].T, axis=0, dtype=np.uint32)
        origin = int(saved["origin"])
        return [
            Column(
                int(start),
                Sample(int(low), cells[i, low - origin : low - origin + size], int(bid), int(ask)),
            )
            for i, (start, low, size, bid, ask) in enumerate(
                zip(
                    saved["start"],
                    saved["low"],
                    saved["size"],
                    saved["bid"],
                    saved["ask"],
                    strict=True,
                )
            )
        ]


@dataclass(frozen=True, slots=True)
class Summary:
    """A minute in one column. Only prices known in every one of its columns are in it."""

    low: int
    average: NDArray[np.uint32]
    largest: NDArray[np.uint32]
    bid: int  # of the last second
    ask: int

    def sample(self, value: Literal["average", "largest"]) -> Sample:
        cells = self.average if value == "average" else self.largest
        return Sample(self.low, cells, self.bid, self.ask)


def pack_summary(columns: list[Column]) -> bytes:
    low, cells, known = _matrix(columns)
    always = np.flatnonzero(known.all(axis=0))
    if len(always):
        cells, low = cells[:, always[0] : always[-1] + 1], low + int(always[0])
    else:  # the price moved so far that no price was known all the time
        cells = cells[:, :0]
    average = np.rint(cells.mean(axis=0, dtype=np.float64)) if cells.size else cells[0]
    last = columns[-1].sample
    return _save(
        low=np.array([low, last.bid, last.ask], dtype=np.int64),
        average=np.minimum(average, MAX_QTY).astype(np.uint32),
        largest=cells.max(axis=0) if cells.size else cells[0],
    )


def unpack_summary(data: bytes) -> Summary:
    with np.load(io.BytesIO(data), allow_pickle=False) as saved:
        low, bid, ask = (int(x) for x in saved["low"])
        return Summary(low, saved["average"], saved["largest"], bid, ask)
