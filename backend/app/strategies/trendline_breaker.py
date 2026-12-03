"""Trendline Breaker (TLB): a built-in, versioned signal model (docs/29 section 14).

A pure port of docs/reference/trendline_breaker.pine: no I/O, no clock, Decimal prices, UTC epoch
seconds. The same closed bars and parameters always give the same output. The value at bar i uses
only bars <= i, so a replay that stops at bar i sees exactly what a full run showed there.

Order of work within a bar, as in the source:
  1. swing detection (a swing is known `swing_length` bars after it happened),
  2. line replacement (a newer valid pair replaces a line while no trade of that side is open),
  3. exits of open trades (time exit at the open, then stop, then target),
  4. break and retest on each side that has no open trade,
  5. one side wins when both qualify (a bullish bar takes the long),
  6. dropped lines are cleared, then entries are made (an entry bar can hit the target at once).

Pivot tie rule: a bar is a swing when its high (low) is greater (lower) than or equal to every
other bar within `swing_length` bars on each side. This is how `ta.pivothigh` and `ta.pivotlow`
are commonly reimplemented; it is NOT verified against TradingView here (docs/29 section 14.9).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import Literal

MODEL_NAME = "trendline_breaker"
MODEL_VERSION = 1
DIRECTIONS = ("both", "long", "short")
PRECISION = 40
ZERO = Decimal(0)

Side = Literal["long", "short"]
LineState = Literal["none", "active", "broken"]
EventKind = Literal["break", "entry", "rejected", "dropped", "tp", "sl", "time_exit"]


@dataclass(frozen=True)
class TlbBar:
    time: int  # opening time, UTC epoch seconds
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(frozen=True)
class TlbParams:
    swing_length: int = 5
    retest_bars: int = 20
    direction: str = "both"
    stop_buffer_ticks: int = 0
    risk_reward: Decimal = Decimal("2")
    max_bars_in_trade: int = 0  # 0: off

    def check(self) -> None:
        if not 1 <= self.swing_length <= 100:
            raise ValueError("swing_length must be from 1 to 100")
        if not 1 <= self.retest_bars <= 1000:
            raise ValueError("retest_bars must be from 1 to 1000")
        if self.direction not in DIRECTIONS:
            raise ValueError(f"direction must be one of {', '.join(DIRECTIONS)}")
        if not 0 <= self.stop_buffer_ticks <= 100_000:
            raise ValueError("stop_buffer_ticks must be from 0 to 100000")
        if not ZERO < self.risk_reward <= 100:
            raise ValueError("risk_reward must be more than 0 and at most 100")
        if not 0 <= self.max_bars_in_trade <= 100_000:
            raise ValueError("max_bars_in_trade must be from 0 to 100000")


@dataclass(frozen=True)
class Line:
    """A straight line through two swing points, by TIME: it continues across gaps."""

    side: Side  # long: resistance (broken upward); short: support (broken downward)
    t1: int
    p1: Decimal
    t2: int
    p2: Decimal

    def price_at(self, time: int) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = PRECISION
            return self.p2 + (self.p2 - self.p1) * (time - self.t2) / (self.t2 - self.t1)


@dataclass(frozen=True)
class Event:
    index: int
    time: int
    kind: EventKind
    side: Side
    price: Decimal | None = None  # the line price (break, entry, rejected, dropped) or the fill
    stop: Decimal | None = None
    target: Decimal | None = None
    reason: str = ""


@dataclass(frozen=True)
class LineView:
    """One side's line at the close of a bar."""

    state: LineState = "none"
    line: Line | None = None
    price: Decimal | None = None  # the line's price at this bar's time
    stop: Decimal | None = None  # set once broken
    break_index: int | None = None


@dataclass(frozen=True)
class BarOutput:
    index: int
    time: int
    resistance: LineView
    support: LineView
    events: tuple[Event, ...]


@dataclass(frozen=True)
class Trade:
    side: Side
    entry_index: int
    entry_time: int
    entry: Decimal
    stop: Decimal
    target: Decimal
    exit_index: int | None = None
    exit_time: int | None = None
    exit_price: Decimal | None = None
    exit_reason: str = ""  # tp | sl | time_exit | "" while open

    @property
    def result(self) -> Decimal | None:
        """Price difference in the trade's favour, or None while open."""
        if self.exit_price is None:
            return None
        return self.exit_price - self.entry if self.side == "long" else self.entry - self.exit_price


@dataclass(frozen=True)
class Segment:
    """One drawn line for the chart: from its first anchor to where it ended (or the last bar)."""

    side: Side
    t1: int
    p1: Decimal
    t2: int  # second anchor
    p2: Decimal
    end_time: int
    end_price: Decimal
    broken: bool
    ended: str  # open | dropped | used | replaced


@dataclass
class TlbResult:
    params: TlbParams
    tick_size: Decimal
    bars: list[BarOutput] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)

    def events(self) -> list[Event]:
        return [e for b in self.bars for e in b.events]

    def digest(self) -> str:
        """A hash of the parameters and every event: equal inputs give an equal hash."""
        body = {
            "model": [MODEL_NAME, MODEL_VERSION],
            "params": [
                self.params.swing_length,
                self.params.retest_bars,
                self.params.direction,
                self.params.stop_buffer_ticks,
                format(self.params.risk_reward.normalize(), "f"),
                self.params.max_bars_in_trade,
            ],
            "tick": format(self.tick_size.normalize(), "f"),
            "events": [
                [
                    e.index,
                    e.time,
                    e.kind,
                    e.side,
                    _text(e.price),
                    _text(e.stop),
                    _text(e.target),
                    e.reason,
                ]
                for e in self.events()
            ],
        }
        return hashlib.sha256(json.dumps(body, separators=(",", ":")).encode()).hexdigest()


def _text(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal("0.0000000001")), "f")


class _Side:
    """The state of one side. `long` is the resistance line, `short` the support line."""

    def __init__(self, side: Side) -> None:
        self.side = side
        self.p1: Decimal | None = None
        self.t1 = 0
        self.p2: Decimal | None = None
        self.t2 = 0
        self.gen = 0  # swings seen on this side
        self.armed = -1  # the generation last looked at for replacing the line
        self.on = False
        self.broken = False
        self.break_index = -1
        self.stop: Decimal | None = None
        self.line: Line | None = None
        self.seg_start = 0  # index into the segment list for the live line
        # the trade
        self.open = False
        self.entry = ZERO
        self.trade_stop = ZERO
        self.target = ZERO
        self.entry_index = 0

    def valid_pair(self) -> bool:
        if self.p1 is None or self.p2 is None or self.t2 <= self.t1:
            return False
        return self.p2 < self.p1 if self.side == "long" else self.p2 > self.p1


class TrendlineBreaker:
    """Feed closed bars one at a time with `step`; `run` does it for a list."""

    def __init__(self, tick_size: Decimal, params: TlbParams | None = None) -> None:
        self.params = params or TlbParams()
        self.params.check()
        if tick_size <= ZERO:
            raise ValueError("tick_size must be more than 0")
        self.tick = tick_size
        self.buffer = self.params.stop_buffer_ticks * tick_size
        self.bars: list[TlbBar] = []
        self.res = _Side("long")
        self.sup = _Side("short")
        self.result = TlbResult(self.params, tick_size)
        self._open_at: dict[Side, int] = {}  # index in result.trades of each open trade
        self._live: dict[Side, list[int]] = {"long": [], "short": []}

    # ------------------------------------------------------------------ one bar

    def step(self, bar: TlbBar) -> BarOutput:
        if self.bars and bar.time <= self.bars[-1].time:
            raise ValueError("bars must be strictly ascending by time")
        self.bars.append(bar)
        i = len(self.bars) - 1
        events: list[Event] = []
        self._swings(i)
        self._arm(self.res, i, bar)
        self._arm(self.sup, i, bar)
        res_px = self._price(self.res, bar.time)
        sup_px = self._price(self.sup, bar.time)
        self._exits(self.res, i, bar, events)
        self._exits(self.sup, i, bar, events)

        allow_long = self.params.direction != "short"
        allow_short = self.params.direction != "long"
        long_plan = self._evaluate(self.res, i, bar, res_px, allow_long, events)
        short_plan = self._evaluate(self.sup, i, bar, sup_px, allow_short, events)
        if long_plan.take and short_plan.take:
            if bar.close > bar.open:
                short_plan.take = False
            else:
                long_plan.take = False
        for state, plan, px in ((self.res, long_plan, res_px), (self.sup, short_plan, sup_px)):
            if plan.drop and state.on:
                self._end(state, i, bar, px, "dropped")
                kind: EventKind = "rejected" if plan.rejected else "dropped"
                events.append(self._event(i, bar, kind, state.side, px, reason=plan.reason))
        for state, plan, px in ((self.res, long_plan, res_px), (self.sup, short_plan, sup_px)):
            if plan.take:
                assert px is not None and plan.stop is not None and plan.target is not None
                self._end(state, i, bar, px, "used")
                self._enter(state, i, bar, px, plan.stop, plan.target, events)
        out = BarOutput(
            i, bar.time, self._view(self.res, bar), self._view(self.sup, bar), tuple(events)
        )
        self.result.bars.append(out)
        return out

    # ------------------------------------------------------------------ the steps

    def _swings(self, i: int) -> None:
        length = self.params.swing_length
        if i < 2 * length:
            return
        window = self.bars[i - 2 * length : i + 1]
        candidate = self.bars[i - length]
        if candidate.high >= max(b.high for b in window):
            self._swing(self.res, candidate.high, candidate.time)
        if candidate.low <= min(b.low for b in window):
            self._swing(self.sup, candidate.low, candidate.time)

    @staticmethod
    def _swing(state: _Side, price: Decimal, time: int) -> None:
        state.p1, state.t1 = state.p2, state.t2
        state.p2, state.t2 = price, time
        state.gen += 1

    def _arm(self, state: _Side, i: int, bar: TlbBar) -> None:
        """A newer valid pair replaces the line only while no trade of this side is open; a pair
        that is not valid leaves the line alone. Looked at once per swing, or later when the
        trade has closed."""
        if state.open or state.armed == state.gen:
            return
        if state.valid_pair():
            if state.on:
                self._end(state, i, bar, self._price(state, bar.time), "replaced")
            assert state.p1 is not None and state.p2 is not None
            state.line = Line(state.side, state.t1, state.p1, state.t2, state.p2)
            state.on = True
            state.broken = False
            state.break_index = -1
            state.stop = None
            self._live[state.side] = [len(self.result.segments)]
            self.result.segments.append(
                Segment(
                    state.side,
                    state.t1,
                    state.p1,
                    state.t2,
                    state.p2,
                    bar.time,
                    state.p2,
                    False,
                    "open",
                )
            )
        state.armed = state.gen

    @staticmethod
    def _price(state: _Side, time: int) -> Decimal | None:
        if not state.on or state.line is None or state.line.t2 == state.line.t1:
            return None
        return state.line.price_at(time)

    def _exits(self, state: _Side, i: int, bar: TlbBar, events: list[Event]) -> None:
        if not state.open:
            return
        long = state.side == "long"
        limit = self.params.max_bars_in_trade
        if limit > 0 and i - state.entry_index >= limit:
            self._close(state, i, bar, bar.open, "time_exit", events)
        elif (bar.low <= state.trade_stop) if long else (bar.high >= state.trade_stop):
            self._close(state, i, bar, state.trade_stop, "sl", events)
        elif (bar.high >= state.target) if long else (bar.low <= state.target):
            self._close(state, i, bar, state.target, "tp", events)

    def _close(
        self, state: _Side, i: int, bar: TlbBar, price: Decimal, reason: str, events: list[Event]
    ) -> None:
        state.open = False
        at = self._open_at.pop(state.side)
        trade = self.result.trades[at]
        done = Trade(
            trade.side,
            trade.entry_index,
            trade.entry_time,
            trade.entry,
            trade.stop,
            trade.target,
            i,
            bar.time,
            price,
            reason,
        )
        self.result.trades[at] = done
        kind: EventKind = (
            "time_exit" if reason == "time_exit" else ("sl" if reason == "sl" else "tp")
        )
        events.append(self._event(i, bar, kind, state.side, price, state.trade_stop, state.target))

    def _evaluate(
        self,
        state: _Side,
        i: int,
        bar: TlbBar,
        px: Decimal | None,
        allowed: bool,
        events: list[Event],
    ) -> _Plan:
        plan = _Plan()
        if not (allowed and state.on and not state.open and px is not None):
            return plan
        long = state.side == "long"
        if not state.broken:
            if (bar.close > px) if long else (bar.close < px):
                stop = bar.low - self.buffer if long else bar.high + self.buffer
                if (stop < px) if long else (stop > px):
                    state.broken, state.break_index, state.stop = True, i, stop
                    events.append(self._event(i, bar, "break", state.side, px, stop))
                else:
                    plan.drop, plan.reason = True, "the break candle's stop is not beyond the line"
            return plan
        assert state.stop is not None
        age = i - state.break_index
        risk = px - state.stop if long else state.stop - px
        touched = (
            (bar.low <= px and bar.close > px) if long else (bar.high >= px and bar.close < px)
        )
        if age > self.params.retest_bars:
            plan.drop, plan.reason = True, "the retest window passed"
        elif age >= 1 and touched:
            reached = (bar.low <= state.stop) if long else (bar.high >= state.stop)
            if reached:
                plan.drop, plan.rejected, plan.reason = True, True, "structure broken"
            elif risk > ZERO:
                plan.take, plan.stop = True, state.stop
                reach = self.params.risk_reward * risk
                plan.target = px + reach if long else px - reach
            else:
                plan.drop, plan.reason = True, "the stop is no longer beyond the line"
        return plan

    def _end(self, state: _Side, i: int, bar: TlbBar, price: Decimal | None, why: str) -> None:
        """The line stops here: it is dropped, used by a trade, or replaced."""
        live = self._live[state.side]
        if live:
            seg = self.result.segments[live[0]]
            end_price = price if price is not None else seg.p2
            self.result.segments[live[0]] = Segment(
                seg.side, seg.t1, seg.p1, seg.t2, seg.p2, bar.time, end_price, state.broken, why
            )
            self._live[state.side] = []
        if why != "replaced":
            state.on = False
            state.broken = False

    def _enter(
        self,
        state: _Side,
        i: int,
        bar: TlbBar,
        entry: Decimal,
        stop: Decimal,
        target: Decimal,
        events: list[Event],
    ) -> None:
        long = state.side == "long"
        state.entry, state.trade_stop, state.target, state.entry_index = entry, stop, target, i
        events.append(self._event(i, bar, "entry", state.side, entry, stop, target))
        trade = Trade(state.side, i, bar.time, entry, stop, target)
        self._open_at[state.side] = len(self.result.trades)
        self.result.trades.append(trade)
        state.open = True
        if (bar.low <= stop) if long else (bar.high >= stop):
            self._close(state, i, bar, stop, "sl", events)
        elif (bar.high >= target) if long else (bar.low <= target):
            self._close(state, i, bar, target, "tp", events)

    def _view(self, state: _Side, bar: TlbBar) -> LineView:
        if not state.on or state.line is None:
            return LineView()
        return LineView(
            "broken" if state.broken else "active",
            state.line,
            self._price(state, bar.time),
            state.stop if state.broken else None,
            state.break_index if state.broken else None,
        )

    @staticmethod
    def _event(
        i: int,
        bar: TlbBar,
        kind: EventKind,
        side: Side,
        price: Decimal | None,
        stop: Decimal | None = None,
        target: Decimal | None = None,
        reason: str = "",
    ) -> Event:
        return Event(i, bar.time, kind, side, price, stop, target, reason)

    # ------------------------------------------------------------------ finishing

    def finish(self) -> TlbResult:
        """Close the open line segments at the last bar so the result can be drawn."""
        if self.bars:
            last = self.bars[-1]
            for state in (self.res, self.sup):
                live = self._live[state.side]
                if live and state.on:
                    seg = self.result.segments[live[0]]
                    price = self._price(state, last.time) or seg.p2
                    self.result.segments[live[0]] = Segment(
                        seg.side,
                        seg.t1,
                        seg.p1,
                        seg.t2,
                        seg.p2,
                        last.time,
                        price,
                        state.broken,
                        "open",
                    )
        return self.result

    def next_price(self, side: Side, time: int) -> Decimal | None:
        """The live line's price at a later time (a limit order rests there), or None."""
        state = self.res if side == "long" else self.sup
        if not state.on or state.line is None:
            return None
        return state.line.price_at(time)


@dataclass
class _Plan:
    take: bool = False
    drop: bool = False
    rejected: bool = False
    stop: Decimal | None = None
    target: Decimal | None = None
    reason: str = ""


def run(bars: list[TlbBar], tick_size: Decimal, params: TlbParams | None = None) -> TlbResult:
    model = TrendlineBreaker(tick_size, params)
    for bar in bars:
        model.step(bar)
    return model.finish()
