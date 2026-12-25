"""Volume traded at each price inside a bar: footprint rows, point of control and imbalances.

Every trade is kept by minute and price tick, so any bar length and any row size is a sum of the
same numbers and the rows of a bar always add up to the bar.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import IntFlag

from app.orderflow.flow import DAY, MINUTE, Bar, TradeFlow
from app.orderflow.types import TradePrint

KEEP_MS = DAY
STACK = 3  # rows in a row that make a stacked imbalance

Volume = tuple[int, int]  # (bought, sold) by the aggressor, in lot steps


class Mark(IntFlag):
    """Imbalances of a row. DIAGONAL compares with the neighbouring row, SAME within the row."""

    DIAGONAL_BUY = 1
    DIAGONAL_SELL = 2
    SAME_BUY = 4
    SAME_SELL = 8
    STACKED_BUY = 16
    STACKED_SELL = 32


@dataclass(slots=True)
class _Minute:
    bar: Bar
    levels: dict[int, list[int]] = field(default_factory=dict)  # price tick: [bought, sold]
    changed: int = 0
    _copied: int = 0  # `changed` when the copy was made
    _copy: tuple[Bar, dict[int, Volume]] | None = None

    def copy(self) -> tuple[Bar, dict[int, Volume]]:
        """The same one until another trade arrives, so a day is not copied for each reader."""
        if self._copy is None or self._copied != self.changed:
            levels = {price: (buy, sell) for price, (buy, sell) in self.levels.items()}
            self._copy, self._copied = (replace(self.bar), levels), self.changed
        return self._copy


@dataclass(frozen=True, slots=True)
class Head:
    """What tells whether a bar has to be sent again."""

    start_ms: int
    changed: int  # number of the last trade counted in it, 0 without one
    complete: bool
    forming: bool


@dataclass(frozen=True, slots=True)
class FootRow:
    row: int  # covers ticks row * size to (row + 1) * size - 1
    buy: int
    sell: int
    marks: int


@dataclass(frozen=True, slots=True)
class FootBar:
    bar: Bar
    rows: list[FootRow]  # lowest price first; a row that is not listed had no trade
    poc: int | None


class Footprint:
    def __init__(self, flow: TradeFlow, keep_ms: int = KEEP_MS) -> None:
        self.flow = flow
        self.count = 0
        self._keep_ms = keep_ms
        self._minutes: dict[int, _Minute] = {}
        self._pruned_to = 0
        self._newest_ms = 0

    def add(self, trade: TradePrint) -> None:
        """Only trades the flow counted: it has already thrown out the repeated ones."""
        start = trade.exchange_ts_ms - trade.exchange_ts_ms % MINUTE
        if start < self._pruned_to:
            return
        minute = self._minutes.get(start)
        if minute is None:
            minute = self._minutes[start] = _Minute(Bar(start))
            limit = start - self._keep_ms
            while (oldest := next(iter(self._minutes))) < limit:
                del self._minutes[oldest]
                self._pruned_to = max(self._pruned_to, limit)
        self.count += 1
        self._newest_ms = max(self._newest_ms, trade.exchange_ts_ms)
        minute.changed = self.count
        minute.bar.add(trade)
        level = minute.levels.setdefault(trade.price, [0, 0])
        level[0 if trade.aggressor == "BUY" else 1] += trade.qty

    def minutes(self) -> Iterator[tuple[int, Bar, dict[int, list[int]]]]:
        """Each minute with a trade: a number that grows with every change, its bar and prices."""
        for minute in self._minutes.values():
            yield minute.changed, minute.bar, minute.levels

    def copy(self, start_ms: int, end_ms: int) -> list[tuple[Bar, dict[int, Volume]]]:
        """The minutes in the range and the nearest one on each side, safe to read elsewhere while
        trades go on arriving."""
        starts = sorted(self._minutes)
        first = max(0, bisect_left(starts, start_ms) - 1)
        chosen = [self._minutes[at] for at in starts[first : bisect_left(starts, end_ms) + 1]]
        return [minute.copy() for minute in chosen]

    def _between(self, start_ms: int, end_ms: int) -> list[_Minute]:
        found = (self._minutes.get(at) for at in range(start_ms, end_ms, MINUTE))
        return [minute for minute in found if minute is not None]

    def heads(self, interval_ms: int, limit: int, now_ms: int) -> list[Head]:
        """The last `limit` bars, oldest first, quiet ones too."""
        first = self.flow.first_ms
        if first is None:
            return []
        newest = max(now_ms, self._newest_ms)
        newest -= newest % interval_ms
        earliest = max(first, self._pruned_to)
        start = max(newest - (limit - 1) * interval_ms, earliest - earliest % interval_ms)
        return [
            Head(
                start_ms=at,
                changed=max((m.changed for m in self._between(at, at + interval_ms)), default=0),
                complete=at >= self._pruned_to and self.flow.covers(at, at + interval_ms),
                forming=at + interval_ms > now_ms,
            )
            for at in range(start, newest + 1, interval_ms)
        ]

    def bar(self, start_ms: int, interval_ms: int, size: int, ratio: int, least: int) -> FootBar:
        """One bar in rows of `size` ticks. An imbalance needs `ratio` times the other side and at
        least `least` lot steps."""
        bar = Bar(start_ms)
        rows: dict[int, Volume] = {}
        for minute in self._between(start_ms, start_ms + interval_ms):
            bar.merge(minute.bar)
            _add(rows, minute.levels, size)
        marks = imbalances(rows, ratio, least)
        found = [FootRow(row, *rows[row], int(marks.get(row, 0))) for row in sorted(rows)]
        return FootBar(bar, found, point_of_control(rows))

    def traded(self, since_ms: int, size: int) -> dict[int, Volume]:
        """What traded in each row since the start of the minute of `since_ms`."""
        since = since_ms - since_ms % MINUTE
        rows: dict[int, Volume] = {}
        for minute in self._between(since, self._newest_ms + 1):
            _add(rows, minute.levels, size)
        return rows


def _add(rows: dict[int, Volume], levels: dict[int, list[int]], size: int) -> None:
    for price, (buy, sell) in levels.items():
        row = price // size
        bought, sold = rows.get(row, (0, 0))
        rows[row] = (bought + buy, sold + sell)


def point_of_control(rows: dict[int, Volume]) -> int | None:
    return busiest({row: buy + sell for row, (buy, sell) in rows.items()})


def busiest(volumes: Mapping[int, int]) -> int | None:
    """The row with the most volume. A tie goes to the row nearest the middle, then the lower."""
    if not volumes:
        return None
    ends, top = min(volumes) + max(volumes), max(volumes.values())
    found = [row for row, volume in volumes.items() if volume == top]
    return min(found, key=lambda row: (abs(2 * row - ends), row))


def imbalances(rows: dict[int, Volume], ratio: int, least: int) -> dict[int, Mark]:
    """Aggressive buying at a price meets the sellers' offers there, aggressive selling the bids
    one row lower. So buying is compared diagonally with the selling one row below, and selling
    with the buying one row above.

    Past the highest and lowest row of the bar nothing could trade, which says nothing about
    either side, so no comparison is made there. A quiet row inside the bar does count as zero."""
    if not rows:
        return {}
    low, high = min(rows), max(rows)
    marks: dict[int, Mark] = {}

    def wins(one: int, other: int) -> bool:
        return one > 0 and one >= least and one >= ratio * other

    for row, (buy, sell) in rows.items():
        mark = Mark(0)
        if row > low and wins(buy, rows.get(row - 1, (0, 0))[1]):
            mark |= Mark.DIAGONAL_BUY
        if row < high and wins(sell, rows.get(row + 1, (0, 0))[0]):
            mark |= Mark.DIAGONAL_SELL
        if wins(buy, sell):
            mark |= Mark.SAME_BUY
        if wins(sell, buy):
            mark |= Mark.SAME_SELL
        if mark:
            marks[row] = mark
    for single, stacked in (
        (Mark.DIAGONAL_BUY, Mark.STACKED_BUY),
        (Mark.DIAGONAL_SELL, Mark.STACKED_SELL),
    ):
        for run in _runs(sorted(row for row, mark in marks.items() if mark & single)):
            if len(run) >= STACK:
                for row in run:
                    marks[row] |= stacked
    return marks


def _runs(rows: list[int]) -> list[list[int]]:
    """Neighbouring rows grouped together."""
    runs: list[list[int]] = []
    for row in rows:
        if runs and row == runs[-1][-1] + 1:
            runs[-1].append(row)
        else:
            runs.append([row])
    return runs
