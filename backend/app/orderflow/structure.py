"""Fair value gaps, swings, breaks of structure, and divergence and absorption candidates.

Only finished bars count. Every figure carries the time it became *known*, which is later than the
time it happened: a swing is known only when the bars after it are over. Signals and tests must use
the known time. A candidate is a pattern to look at, not a forecast.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from app.orderflow.flow import Bar
from app.orderflow.footprint import Volume
from app.orderflow.profile import Minutes

ABSORB_PERCENT = 99  # a row's volume is high above this share of the rows before it
ABSORB_BARS = 60  # the bars before it that it is compared with
ABSORB_MIN_ROWS = 50

Way = Literal["UP", "DOWN"]


@dataclass(frozen=True, slots=True)
class Candle:
    """A finished bar. Without a trade it has no prices."""

    bar: Bar
    end_ms: int
    complete: bool  # no trade is missing in it
    cvd: int  # at its end, from any fixed starting point


@dataclass(slots=True)
class Gap:
    """The space between bar 1 and bar 3 that bar 2 jumped over."""

    way: Way
    low: int
    high: int
    start_ms: int  # bar 2
    known_ms: int
    state: Literal["OPEN", "PARTLY", "FILLED"] = "OPEN"
    left: tuple[int, int] = (0, 0)  # the part no trade came back to
    touched_ms: int | None = None  # known at the end of that bar
    filled_ms: int | None = None
    certain: bool = True  # False: trades are missing since, so it may be filled further


@dataclass(frozen=True, slots=True)
class Swing:
    kind: Literal["HIGH", "LOW"]
    price: int
    at_ms: int
    known_ms: int
    cvd: int
    complete: bool


@dataclass(frozen=True, slots=True)
class Break:
    """A close beyond the last swing: with the trend (BOS) or against it (CHOCH)."""

    kind: Literal["BOS", "CHOCH"]
    way: Way
    price: int
    swing_ms: int
    at_ms: int
    known_ms: int
    complete: bool


@dataclass(frozen=True, slots=True)
class Divergence:
    """The price made a new extreme and the CVD did not."""

    way: Way  # the side it speaks for: DOWN at two highs, UP at two lows
    first: Swing
    second: Swing
    known_ms: int
    complete: bool


@dataclass(frozen=True, slots=True)
class Absorption:
    """Much aggressive volume in one price row, and the price hardly went on."""

    side: Literal["BUY", "SELL"]  # the aggressor
    row: int
    qty: int
    moved: int  # ticks beyond the row until the end of the next bar
    at_ms: int
    known_ms: int


def candles(
    minutes: Minutes, first_ms: int, end_ms: int, length_ms: int, size: int
) -> tuple[list[Candle], list[dict[int, Volume]]]:
    """Bars that begin before `end_ms`, quiet ones too, and the volume in each of their rows."""
    found, levels, cvd = [], [], 0
    for start in range(first_ms, end_ms, length_ms):
        bar, rows = Bar(start), dict[int, Volume]()
        for part in minutes.between(start, start + length_ms):
            bar.merge(part.bar)
            for price, (buy, sell) in part.levels.items():
                bought, sold = rows.get(price // size, (0, 0))
                rows[price // size] = (bought + buy, sold + sell)
        cvd += bar.delta
        end = start + length_ms
        found.append(Candle(bar, end, minutes.whole(start, end), cvd))
        levels.append(rows)
    return found, levels


def gaps(candles: Sequence[Candle], least: int = 1) -> list[Gap]:
    """Gaps of at least `least` ticks. Three bars with every trade are needed: a missing trade
    could lie inside the gap."""
    found: list[Gap] = []
    for n, candle in enumerate(candles):
        _fill(found, candle)
        if n < 2:
            continue
        one, two = candles[n - 2], candles[n - 1]
        if not (one.complete and two.complete and candle.complete):
            continue
        a, c = one.bar, candle.bar
        if (
            a.high is None
            or a.low is None
            or c.high is None
            or c.low is None
            or two.bar.open is None
        ):
            continue
        way: Way
        if c.low - a.high >= max(least, 1):
            way, low, high = "UP", a.high, c.low
        elif a.low - c.high >= max(least, 1):
            way, low, high = "DOWN", c.high, a.low
        else:
            continue
        found.append(Gap(way, low, high, two.bar.start_ms, candle.end_ms, left=(low, high)))
    return found


def _fill(found: list[Gap], candle: Candle) -> None:
    for gap in found:
        if gap.state == "FILLED":
            continue
        gap.certain &= candle.complete
        if candle.bar.low is None or candle.bar.high is None:
            continue
        low, high = gap.left
        if gap.way == "UP":
            high = min(high, candle.bar.low)
        else:
            low = max(low, candle.bar.high)
        if (low, high) == gap.left:
            continue
        gap.touched_ms = gap.touched_ms or candle.end_ms
        if low >= high:
            gap.state, gap.filled_ms, gap.certain = "FILLED", candle.end_ms, True
            gap.left = (gap.low, gap.low) if gap.way == "UP" else (gap.high, gap.high)
        else:
            gap.state, gap.left = "PARTLY", (low, high)


def swings(candles: Sequence[Candle], each_side: int) -> list[Swing]:
    """Highs above, and lows below, the `each_side` traded bars on both sides. Of equal highs the
    first one counts. In the order they became known."""
    traded = [c for c in candles if c.bar.close is not None]
    found: list[Swing] = []
    for n in range(each_side, len(traded) - each_side):
        around = traded[n - each_side : n + each_side + 1]
        middle, known = traded[n], around[-1].end_ms
        complete = all(c.complete for c in around)
        highs = [c.bar.high or 0 for c in around]
        lows = [c.bar.low or 0 for c in around]
        at, cvd = middle.bar.start_ms, middle.cvd
        high, low = highs[each_side], lows[each_side]
        if high > max(highs[:each_side]) and high >= max(highs[each_side + 1 :]):
            found.append(Swing("HIGH", high, at, known, cvd, complete))
        if low < min(lows[:each_side]) and low <= min(lows[each_side + 1 :]):
            found.append(Swing("LOW", low, at, known, cvd, complete))
    return found


def breaks(candles: Sequence[Candle], known: Sequence[Swing]) -> list[Break]:
    """Each swing can be broken once. The first break of all sets the trend."""
    waiting = deque(known)
    high: Swing | None = None
    low: Swing | None = None
    trend: Way | None = None
    found: list[Break] = []
    for candle in candles:
        close = candle.bar.close
        while waiting and waiting[0].known_ms <= candle.end_ms:
            swing = waiting.popleft()
            if swing.kind == "HIGH":
                high = swing
            else:
                low = swing
        if close is None:
            continue
        way: Way
        if high is not None and close > high.price:
            way, broken, high = "UP", high, None
        elif low is not None and close < low.price:
            way, broken, low = "DOWN", low, None
        else:
            continue
        found.append(
            Break(
                "BOS" if trend in (None, way) else "CHOCH",
                way,
                broken.price,
                broken.at_ms,
                candle.bar.start_ms,
                candle.end_ms,
                broken.complete and candle.complete,
            )
        )
        trend = way
    return found


def divergences(candles: Sequence[Candle], known: Sequence[Swing]) -> list[Divergence]:
    """Two swings of one kind after each other. Complete: no trade is missing between them."""
    holes = [c.bar.start_ms for c in candles if not c.complete]
    last: dict[str, Swing] = {}
    found: list[Divergence] = []
    for swing in known:
        before, last[swing.kind] = last.get(swing.kind), swing
        if before is None:
            continue
        up = swing.kind == "LOW"
        further = swing.price < before.price if up else swing.price > before.price
        agrees = swing.cvd < before.cvd if up else swing.cvd > before.cvd
        if further and not agrees:
            whole = swing.complete and not any(before.at_ms < at <= swing.at_ms for at in holes)
            found.append(Divergence("UP" if up else "DOWN", before, swing, swing.known_ms, whole))
    return found


def absorptions(
    candles: Sequence[Candle], rows: Sequence[Mapping[int, Volume]], size: int, move: int
) -> list[Absorption]:
    """Rows with more volume of one side than 99% of the rows of the 60 bars before, after which
    the price went less than `move` ticks further by the end of the next traded bar."""
    earlier: deque[np.ndarray] = deque(maxlen=ABSORB_BARS)
    waiting: list[tuple[Literal["BUY", "SELL"], int, int, Candle]] = []
    found: list[Absorption] = []
    for candle, levels in zip(candles, rows, strict=True):
        high, low = candle.bar.high, candle.bar.low
        if high is None or low is None:
            continue
        for side, row, qty, begun in waiting:
            top, bottom = max(high, begun.bar.high or high), min(low, begun.bar.low or low)
            moved = top - ((row + 1) * size - 1) if side == "BUY" else row * size - bottom
            if moved < move and candle.complete:
                at = begun.bar.start_ms
                found.append(Absorption(side, row, qty, max(0, moved), at, candle.end_ms))
        waiting = []
        limit = _limit(earlier)
        if limit is not None and candle.complete:
            for row, (buy, sell) in levels.items():
                if buy > limit:
                    waiting.append(("BUY", row, buy, candle))
                if sell > limit:
                    waiting.append(("SELL", row, sell, candle))
        sizes = [qty for both in levels.values() for qty in both if qty]
        earlier.append(np.array(sizes, dtype=np.int64))
    return found


def _limit(earlier: deque[np.ndarray]) -> int | None:
    """Nearest rank, as for large trades."""
    if sum(map(len, earlier)) < ABSORB_MIN_ROWS:
        return None
    known = np.concatenate(earlier)
    place = (ABSORB_PERCENT * len(known) + 99) // 100 - 1
    return int(np.partition(known, place)[place])
