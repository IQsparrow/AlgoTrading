"""Liquidity walls: resting quantities that stand out, how long they stay and how they go.

Read once a second from the heatmap's columns, one second late, so that the trades of that second
are here. A fall in the quantity is compared with what traded at that price: the part that traded
was taken, the rest was withdrawn. When trades are missing the fall stays unexplained.

This is aggregated depth. It does not show who placed an order, why it went, or what is hidden.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

import numpy as np

from app.orderflow.flow import SECOND, TradeFlow
from app.orderflow.heatmap import KEEP_SECONDS, Cells, Column, Heatmap, Sample
from app.orderflow.types import TradePrint

REACH = 500  # ticks from the best price in which a wall can begin
PERCENT = 99  # a wall is larger than this share of the levels in reach
MIN_LEVELS = 20  # fewer levels than this say nothing about what is large
ROLL_SECONDS = 60  # the threshold is the mean over this time
HOLD_MS = 5 * SECOND  # it must stay this long before it counts as a wall
END_SHARE = 2  # it ends below the threshold divided by this, so it does not flicker
CHANGE_PERCENT = 25  # a smaller change is no event
RESTORE_MS = 10 * SECOND  # quantity that comes back this soon after a trade is a replenishment
MOVE_MS = 5 * SECOND
MOVE_TICKS = 100
MOVE_PERCENT = 25  # difference in size of a wall that moved
GRACE_MS = SECOND  # wait this long for the trades of a second
FORGET_MS = 60 * SECOND  # after a longer hole in the book nothing is taken over
MAX_ENDED = 300
MAX_EVENTS = 500
FULL_RATIO = 4  # times the threshold for the full marks for size
FULL_MS = 300 * SECOND

Side = Literal["BID", "ASK"]
SIDES: tuple[Side, Side] = ("BID", "ASK")
End = Literal["traded", "withdrawn", "unexplained", "outgrown", "unseen"]


class Kind(StrEnum):
    CREATED = "WALL_CREATED"
    UPDATED = "WALL_UPDATED"
    REDUCED = "WALL_REDUCED"
    WITHDRAWN = "WALL_WITHDRAWN"
    REPLENISHED = "WALL_REPLENISHED"
    MIGRATED = "WALL_MIGRATED"
    EXPIRED = "WALL_EXPIRED"


@dataclass(slots=True)
class Tally:
    """What happened to the quantity. `qty = start + added + replenished - the rest`."""

    traded: int = 0
    withdrawn: int = 0
    unexplained: int = 0  # it fell while trades are missing
    added: int = 0
    replenished: int = 0

    def add(self, other: Tally) -> None:
        self.traded += other.traded
        self.withdrawn += other.withdrawn
        self.unexplained += other.unexplained
        self.added += other.added
        self.replenished += other.replenished


@dataclass(frozen=True, slots=True)
class Score:
    """How much a wall stands out, 0 to 100. It says nothing about what comes next."""

    size: int = 0  # up to 40
    time: int = 0  # up to 30
    distance: int = 0  # up to 30

    @property
    def total(self) -> int:
        return self.size + self.time + self.distance


@dataclass(slots=True)
class Wall:
    side: Side
    price: int
    since_ms: int
    since_known: bool  # False: it stood there already when the book was first seen
    qty: int
    start: int = 0
    peak: int = 0
    number: int = 0  # 0 until it has stayed long enough
    above_ms: int = 0  # time spent above the threshold
    total: Tally = field(default_factory=Tally)
    score: Score = Score()
    ended_ms: int | None = None
    end: End | None = None
    last_large: int = 0  # its size while it was still above the threshold
    moved_from: int | None = None  # price of the wall whose place it took
    moved_to: int | None = None
    told: int = 0  # quantity at the last event
    since_told: Tally = field(default_factory=Tally)
    late: int = 0  # traded, but the quantity has not fallen yet
    owed: deque[list[int]] = field(default_factory=deque)  # [time, taken and not yet restored]


@dataclass(frozen=True, slots=True)
class WallEvent:
    number: int
    kind: Kind
    at_ms: int  # end of the second in which it happened
    known_ms: int  # the venue's time when it could be known
    wall: int
    side: Side
    price: int
    qty: int
    before: int  # quantity at the event before
    changes: Tally  # since the event before
    end: End | None = None
    from_price: int | None = None
    since_known: bool = True
    score: int = 0
    distance: float = 0.0


def score(ratio: float, above_ms: int, distance: float) -> Score:
    """`ratio`: the quantity over the threshold; `distance`: ticks from the mid."""
    return Score(
        size=round(40 * min(ratio / FULL_RATIO, 1)),
        time=round(30 * min(above_ms / FULL_MS, 1)),
        distance=round(30 * max(0.0, 1 - distance / REACH)),
    )


def quantity(sample: Sample, side: Side, price: int) -> int | None:
    """What rests on that side at a price; None where the book is not known."""
    place = price - sample.low
    if not 0 <= place < len(sample.cells):
        return None
    on_side = price <= sample.bid if side == "BID" else price >= sample.ask
    return int(sample.cells[place]) if on_side else 0


def near(sample: Sample, side: Side, reach: int = REACH) -> tuple[int, Cells]:
    """The lowest price in reach on that side, and the quantities from there."""
    if side == "BID":
        low = max(sample.low, sample.bid - reach)
        return low, sample.cells[low - sample.low : sample.bid - sample.low + 1]
    return sample.ask, sample.cells[sample.ask - sample.low : sample.ask - sample.low + reach + 1]


def concentration(cells: Cells) -> float | None:
    """Share of the resting quantity that sits in the largest row."""
    total = int(cells.sum(dtype=np.uint64))
    return int(np.max(cells)) / total if total else None


def distance(sample: Sample, price: int) -> float:
    """Ticks from the mid."""
    return abs(2 * price - sample.bid - sample.ask) / 2


class Walls:
    def __init__(self) -> None:
        self.standing: dict[tuple[Side, int], Wall] = {}  # also those not yet confirmed
        self.ended: deque[Wall] = deque(maxlen=MAX_ENDED)
        self.events: deque[WallEvent] = deque(maxlen=MAX_EVENTS)
        self.on_event: Callable[[WallEvent], None] | None = None
        self.on_second: Callable[[Column], None] | None = None  # after each second was read
        self.last: Column | None = None
        self.thresholds: dict[Side, float | None] = {"BID": None, "ASK": None}
        self._large: dict[Side, deque[float]] = {
            "BID": deque(maxlen=ROLL_SECONDS),
            "ASK": deque(maxlen=ROLL_SECONDS),
        }
        self._trades: dict[int, dict[int, list[int]]] = {}  # second: price: [bought, sold]
        self._read_ms = -1  # start of the last second read
        self._walls = 0
        self._told = 0

    @property
    def confirmed(self) -> list[Wall]:
        return [wall for wall in self.standing.values() if wall.number]

    def add(self, trade: TradePrint) -> None:
        """Every counted trade, also one that comes late."""
        second = trade.exchange_ts_ms - trade.exchange_ts_ms % SECOND
        sold = trade.aggressor == "SELL"
        if second > self._read_ms:
            level = self._trades.setdefault(second, {}).setdefault(trade.price, [0, 0])
            level[sold] += trade.qty
            return
        wall = self.standing.get(("BID" if sold else "ASK", trade.price))
        if wall is not None and second >= wall.since_ms:
            _explain(wall, trade.qty)

    def follow(self, heat: Heatmap, flow: TradeFlow) -> None:
        """Read the seconds that are over, `GRACE_MS` after their end."""
        until = heat.settled_ms - SECOND - GRACE_MS
        if until <= self._read_ms:
            return
        for column in heat.after(self._read_ms, KEEP_SECONDS):
            if column.start_ms > until:
                break
            end = column.start_ms + SECOND
            traded = self._trades.get(column.start_ms, {})
            whole = flow.covers(column.start_ms, end)
            self.step(column, traded, whole, heat.settled_ms)
            if self.on_second is not None:
                self.on_second(column)
        self._read_ms = until
        for second in [s for s in self._trades if s <= until]:
            del self._trades[second]

    def step(
        self, column: Column, traded: dict[int, list[int]], whole: bool, known_ms: int
    ) -> None:
        """One second of the book, and what traded in it at each price. `whole`: no trade of that
        second is missing."""
        sample, at = column.sample, column.start_ms + SECOND
        gone = 0 if self.last is None else column.start_ms - self.last.start_ms - SECOND
        first = self.last is None or gone > 0
        if gone > FORGET_MS:
            for wall in list(self.standing.values()):
                self._finish(wall, "unseen", at - SECOND - gone, known_ms)
            for sizes in self._large.values():
                sizes.clear()
        self.last = column
        for side in SIDES:
            self._measure(side, near(sample, side)[1])
        for wall in list(self.standing.values()):
            took = traded.get(wall.price, (0, 0))[wall.side == "BID"]
            self._update(wall, sample, took, whole and not gone, at, known_ms)
        for side in SIDES:
            self._look(side, sample, at, first, known_ms)

    def _measure(self, side: Side, cells: Cells) -> None:
        sizes, known = cells[cells > 0], self._large[side]
        if len(sizes) >= MIN_LEVELS:
            known.append(float(np.percentile(sizes, PERCENT)))
        self.thresholds[side] = sum(known) / len(known) if known else None

    def _look(self, side: Side, sample: Sample, at: int, first: bool, known_ms: int) -> None:
        limit = self.thresholds[side]
        if limit is None:
            return
        low, cells = near(sample, side)
        for place in np.nonzero(cells > limit)[0]:
            price, qty = low + int(place), int(cells[place])
            if (side, price) not in self.standing:
                wall = Wall(side, price, at - SECOND, not first, qty, start=qty, told=qty)
                self.standing[(side, price)] = wall
                self._judge(wall, sample, limit)
                self._confirm(wall, sample, at, known_ms)

    def _judge(self, wall: Wall, sample: Sample, limit: float) -> None:
        if wall.qty > limit:
            wall.above_ms += SECOND
            wall.last_large = wall.qty
        wall.peak = max(wall.peak, wall.qty)
        wall.score = score(wall.qty / limit, wall.above_ms, distance(sample, wall.price))

    def _confirm(self, wall: Wall, sample: Sample, at: int, known_ms: int) -> None:
        if wall.above_ms < HOLD_MS:
            return
        self._walls += 1
        wall.number = self._walls
        self._tell(Kind.CREATED, wall, at, known_ms, sample)
        old = next((w for w in reversed(self.ended) if _moved(w, wall)), None)
        if old is not None:
            old.moved_to, wall.moved_from = wall.price, old.price
            self._tell(Kind.MIGRATED, wall, at, known_ms, sample)

    def _update(
        self, wall: Wall, sample: Sample, took: int, whole: bool, at: int, known_ms: int
    ) -> None:
        qty, limit = quantity(sample, wall.side, wall.price), self.thresholds[wall.side]
        if qty is None or limit is None:
            self._finish(wall, "unseen", at - SECOND, known_ms)
            return
        change = _account(wall, qty, took, whole, at)
        wall.total.add(change)
        wall.since_told.add(change)
        wall.qty = qty
        if not wall.number:
            if qty <= limit:  # it did not stay
                del self.standing[(wall.side, wall.price)]
                return
            self._judge(wall, sample, limit)
            self._confirm(wall, sample, at, known_ms)
            return
        ends = qty * END_SHARE < limit
        if not ends:
            self._judge(wall, sample, limit)
        kind = _kind(wall)
        cause = _cause(wall.since_told)
        if kind is not None:
            self._tell(kind, wall, at, known_ms, sample)
        if ends:
            self._finish(wall, cause, at, known_ms)

    def _finish(self, wall: Wall, end: End, at: int, known_ms: int) -> None:
        del self.standing[(wall.side, wall.price)]
        if not wall.number:
            return
        wall.ended_ms, wall.end = at, end
        self.ended.append(wall)
        self._tell(Kind.EXPIRED, wall, at, known_ms, None)

    def _tell(self, kind: Kind, wall: Wall, at: int, known_ms: int, sample: Sample | None) -> None:
        self._told += 1
        event = WallEvent(
            number=self._told,
            kind=kind,
            at_ms=at,
            known_ms=known_ms,
            wall=wall.number,
            side=wall.side,
            price=wall.price,
            qty=wall.qty,
            before=wall.told,
            changes=wall.since_told,
            end=wall.end,
            from_price=wall.moved_from if kind is Kind.MIGRATED else None,
            since_known=wall.since_known,
            score=wall.score.total,
            distance=0.0 if sample is None else distance(sample, wall.price),
        )
        wall.told, wall.since_told = wall.qty, Tally()
        self.events.append(event)
        if self.on_event is not None:
            self.on_event(event)


def _account(wall: Wall, qty: int, took: int, whole: bool, at: int) -> Tally:
    """Where the change of one second came from. The book's message can come a moment after the
    trade, in the next second, so traded quantity waits one second for its fall (`late`)."""
    fall = wall.qty - qty
    out = Tally(traded=took)
    came = max(0, -fall)
    fall = max(0, fall)
    if took:
        wall.owed.append([at, took])
    explained = min(fall, wall.late)
    came += wall.late - explained  # traded, and yet the quantity did not fall: it was refilled
    fall -= explained
    explained = min(fall, took)
    wall.late = took - explained
    fall -= explained
    if whole:
        out.withdrawn = fall
    else:
        out.unexplained = fall
    while wall.owed and wall.owed[0][0] < at - RESTORE_MS:
        wall.owed.popleft()
    while came and wall.owed:
        back = min(came, wall.owed[0][1])
        out.replenished += back
        came -= back
        wall.owed[0][1] -= back
        if not wall.owed[0][1]:
            wall.owed.popleft()
    out.added = came
    return out


def _explain(wall: Wall, qty: int) -> None:
    """A trade of a second that was read already: it explains part of an earlier fall."""
    for tally in (wall.total, wall.since_told):
        left = qty
        part = min(left, tally.unexplained)
        tally.unexplained -= part
        left -= part
        rest = min(left, tally.withdrawn)
        tally.withdrawn -= rest
        tally.traded += part + rest


def _kind(wall: Wall) -> Kind | None:
    """The event that the changes since the last one make, if they are large enough."""
    least, since = wall.told * CHANGE_PERCENT, wall.since_told
    change = 100 * (wall.qty - wall.told)
    if -change >= least and change:
        return Kind.WITHDRAWN if _cause(since) == "withdrawn" else Kind.REDUCED
    if since.replenished and 100 * since.replenished >= least:
        return Kind.REPLENISHED
    return Kind.UPDATED if change and change >= least else None


def _cause(since: Tally) -> End:
    """What took most of the quantity."""
    most = max(since.traded, since.withdrawn, since.unexplained)
    if not most:
        return "outgrown"  # it did not shrink: the levels around it grew
    if since.unexplained == most:
        return "unexplained"
    return "withdrawn" if since.withdrawn == most else "traded"


def _moved(old: Wall, new: Wall) -> bool:
    """`new` appeared soon after `old` was withdrawn, near it and of a similar size."""
    return (
        old.end == "withdrawn"
        and old.moved_to is None
        and old.side == new.side
        and old.price != new.price
        and old.ended_ms is not None
        and new.since_known
        and 0 <= new.since_ms + SECOND - old.ended_ms <= MOVE_MS
        and abs(new.price - old.price) <= MOVE_TICKS
        and 100 * abs(new.start - old.last_large) <= MOVE_PERCENT * old.last_large
    )
