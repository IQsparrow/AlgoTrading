"""Volume profile, value area, VWAP, anchored VWAP and developing point of control.

Everything is a sum over the same minutes the footprint keeps, with what traded at each price tick.
So a profile adds up to its bars, and an average price is exact to the tick, not an estimate from
candles. The minutes come from memory, from the stored ones, or from both.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from app.orderflow.flow import DAY, MINUTE, Bar
from app.orderflow.footprint import Volume, busiest

VALUE_PERCENT = 70  # share of the volume inside the value area


@dataclass(frozen=True, slots=True)
class Part:
    """The trades of one minute, or the part of them that one recording holds."""

    bar: Bar
    levels: Mapping[int, Sequence[int]]  # price tick: (bought, sold)


class Minutes:
    """Minutes in order, and whether trades are missing between two moments.

    The venue numbers its trades, so numbers that run on without a break prove a stretch whole.
    `open_end`: the feed is running, so nothing is missing after the newest trade either."""

    def __init__(self, parts: Iterable[Part], open_end: bool) -> None:
        self.parts = sorted(parts, key=lambda p: (p.bar.start_ms, p.bar.first_id))
        self._starts = [p.bar.start_ms for p in self.parts]
        self._open_end = open_end
        self._broken = [0]  # breaks inside the first n minutes
        self._apart = [0]  # breaks before each of the first n minutes
        before: Bar | None = None
        for part in self.parts:
            bar = part.bar
            lost = bar.trades != bar.last_id - bar.first_id + 1
            self._broken.append(self._broken[-1] + lost)
            follows = before is not None and before.last_id + 1 == bar.first_id
            self._apart.append(self._apart[-1] + (not follows))
            before = bar

    def _span(self, start_ms: int, end_ms: int) -> tuple[int, int]:
        return bisect_left(self._starts, start_ms), bisect_left(self._starts, end_ms)

    def between(self, start_ms: int, end_ms: int) -> list[Part]:
        first, until = self._span(start_ms, end_ms)
        return self.parts[first:until]

    def whole(self, start_ms: int, end_ms: int) -> bool:
        """True when every trade between the two times is here. That needs a trade from before."""
        first, until = self._span(start_ms, end_ms)
        if first == 0:
            return False
        ends = until < len(self.parts)
        if not ends and not self._open_end:
            return False
        return (
            self._broken[until] == self._broken[first]
            and self._apart[until + ends] == self._apart[first]
        )


def join(stored: Iterable[Part], memory: list[Part]) -> list[Part]:
    """A minute of the running feed is in memory and, a little older, in the store: memory wins."""
    held: dict[int, list[Bar]] = {}
    for part in memory:
        held.setdefault(part.bar.start_ms, []).append(part.bar)
    kept = [
        part
        for part in stored
        if not any(
            bar.first_id <= part.bar.last_id and part.bar.first_id <= bar.last_id
            for bar in held.get(part.bar.start_ms, ())
        )
    ]
    return kept + memory


@dataclass(slots=True)
class Average:
    """Volume-weighted average price: the sum of price times quantity over the quantity."""

    amount: int = 0  # ticks times lot steps
    volume: int = 0

    def add(self, part: Part) -> None:
        for price, (buy, sell) in part.levels.items():
            self.amount += price * (buy + sell)
            self.volume += buy + sell

    def copy(self) -> Average | None:
        return Average(self.amount, self.volume) if self.volume else None


@dataclass
class Profile:
    rows: dict[int, Volume] = field(default_factory=dict)  # row n covers ticks n*size and on
    average: Average = field(default_factory=Average)
    bar: Bar = field(default_factory=lambda: Bar(0))
    poc: int | None = None
    value: tuple[int, int] | None = None  # lowest and highest row of the value area


def profile(parts: Iterable[Part], size: int) -> Profile:
    out = Profile()
    for part in parts:
        out.bar.merge(part.bar)
        out.average.add(part)
        for price, (buy, sell) in part.levels.items():
            bought, sold = out.rows.get(price // size, (0, 0))
            out.rows[price // size] = (bought + buy, sold + sell)
    volumes = {row: buy + sell for row, (buy, sell) in out.rows.items()}
    out.poc = busiest(volumes)
    out.value = value_area(volumes)
    return out


def value_area(volumes: Mapping[int, int], percent: int = VALUE_PERCENT) -> tuple[int, int] | None:
    """Grows from the point of control. Each step takes the next traded row above or below,
    whichever holds more, until `percent` of the volume is inside. Equal rows: the nearer one,
    then the upper one. Rows without a trade are passed over, so a jump in price does not count."""
    poc = busiest(volumes)
    if poc is None:
        return None
    rows = sorted(volumes)
    needed = percent * sum(volumes.values())
    low = high = rows.index(poc)
    inside = volumes[poc]
    while 100 * inside < needed:
        above = rows[high + 1] if high + 1 < len(rows) else None
        below = rows[low - 1] if low else None
        if below is None or (
            above is not None
            and (volumes[above], rows[high] - above) >= (volumes[below], below - rows[low])
        ):
            assert above is not None  # some volume is still outside
            high += 1
            inside += volumes[above]
        else:
            low -= 1
            inside += volumes[below]
    return rows[low], rows[high]


@dataclass(frozen=True, slots=True)
class Point:
    """One bar, with every figure as it was known at the end of it."""

    bar: Bar
    complete: bool
    vwap: Average | None  # since 00:00 UTC, the venue's day
    poc: int | None  # row, of the same day up to here
    session_complete: bool
    anchored: Average | None
    anchored_complete: bool


def points(
    minutes: Minutes, first_ms: int, end_ms: int, interval_ms: int, size: int, anchor_ms: int | None
) -> Iterator[Point]:
    """Bars from `first_ms` (the start of a bar) up to `end_ms`, oldest first, quiet ones too."""
    origin = first_ms - first_ms % DAY
    anchored = Average()
    if anchor_ms is not None:
        for part in minutes.between(anchor_ms, origin):
            anchored.add(part)
    average, volumes = Average(), dict[int, int]()
    for start in range(origin, end_ms, interval_ms):
        end = start + interval_ms
        if start % DAY == 0:
            average, volumes = Average(), {}
        bar = Bar(start)
        for part in minutes.between(start, end):
            bar.merge(part.bar)
            average.add(part)
            if anchor_ms is not None and part.bar.start_ms >= anchor_ms:
                anchored.add(part)
            for price, (buy, sell) in part.levels.items():
                row = price // size
                volumes[row] = volumes.get(row, 0) + buy + sell
        if start < first_ms:
            continue
        yield Point(
            bar=bar,
            complete=minutes.whole(start, end),
            vwap=average.copy(),
            poc=busiest(volumes),
            session_complete=minutes.whole(start - start % DAY, end),
            anchored=anchored.copy(),
            anchored_complete=anchor_ms is not None and minutes.whole(anchor_ms, end),
        )


def cut(start_ms: int, end_ms: int) -> tuple[int, int]:
    """Whole minutes: what traded at each price is not known by the second."""
    return start_ms - start_ms % MINUTE, end_ms + -end_ms % MINUTE
