"""Checks a rule document against the order flow, bar by bar (OF-1003).

The app's own rule engine decides; this finds the figures for it. Every figure is the one known at
the end of its bar. A figure that rests on missing data does not exist, so its condition is not
met, and the reason is kept. The number compared is the number shown.

Live feed and replay use the same code. Nothing here can place an order.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from functools import cached_property
from itertools import pairwise
from typing import Any

from app.core.errors import ValidationError
from app.data.timeframes import INTERVAL_SECONDS
from app.fx.backtest import in_market_sessions
from app.orderflow.collector import Collector
from app.orderflow.flow import DAY, HOUR, MINUTE, SECOND
from app.orderflow.footprint import Mark as Row
from app.orderflow.footprint import Volume, busiest, imbalances
from app.orderflow.marks import Mark, Standing
from app.orderflow.profile import Average, Minutes, value_area
from app.orderflow.structure import (
    Candle,
    Swing,
    absorptions,
    breaks,
    candles,
    divergences,
    gaps,
    swings,
)
from app.orderflow.types import InstrumentSpec
from app.orderflow.walls import MAX_EVENTS, WallEvent
from app.strategies.dsl import (
    Condition,
    Const,
    Crossover,
    Group,
    IndicatorSpec,
    OrderFlow,
    StrategyDSL,
)
from app.strategies.engine import (
    ORDERFLOW,
    Bar,
    Values,
    bars_for,
    condition_met,
    entry_allowed,
    exit_met,
    in_session,
    lookback,
    operand_value,
    prepare,
    short_entry_allowed,
    short_exit_met,
)
from app.strategies.orderflow import orderflow_conditions

PROFILE_ROW = 10  # ticks, as the Volume profile tab opens with
ABSORB_ROW = 10
ABSORB_MOVE = 20
STREAK_BARS = 30  # read before the first bar for a run of bars
MAX_SPAN = 7 * DAY  # of trades read for one check
IST_MIDNIGHT = 18 * HOUR + 30 * MINUTE  # in UTC, where the VWAP indicator begins its day
SECONDS = 60

NO_TRADES = "trades are missing in this bar"
NO_DAY = "trades are missing since 00:00 UTC"
NO_BOOK = "the order book was not proven at the end of this bar"
QUIET = "nothing traded in this bar"

Found = tuple[Decimal | None, str]
Params = Mapping[str, Any]
YES: Found = (Decimal(1), "")
NO: Found = (Decimal(0), "")


@dataclass(frozen=True)
class Facts:
    """What a check reads, copied from a running engine so that it can go on meanwhile."""

    spec: InstrumentSpec
    minutes: Minutes
    marks: dict[int, Mark]  # by the end of the minute
    events: list[WallEvent]


def book_facts(source: Collector) -> tuple[dict[int, Mark], list[WallEvent]]:
    return {m.at_ms: m for m in source.marks.kept}, list(source.walls.events)


@dataclass(frozen=True)
class Check:
    path: str
    met: bool
    value: Decimal | None = None  # what the rule read
    other: Decimal | None = None  # what a price rule compared it with
    why: str = ""  # why there is no value


@dataclass(frozen=True)
class Result:
    """One bar. A side the document has no rules for is None."""

    start_ms: int
    end_ms: int
    close: int | None
    complete: bool
    long_entry: bool
    long_exit: bool
    short_entry: bool | None
    short_exit: bool | None
    in_session: bool


@dataclass
class Evaluation:
    results: list[Result]
    _dsl: StrategyDSL = field(repr=False)
    _figures: Figures | None = field(repr=False)

    def indicator(self, name: str) -> Decimal | None:
        """The value of an indicator at the last bar."""
        if self._figures is None:
            return None
        value: Decimal | None = self._figures.values[name]["value"][-1]
        return value

    def checks(self, start_ms: int) -> list[Check]:
        """Every condition of the document at one of the bars, groups too."""
        figures = self._figures
        if figures is None:
            return []
        n = bisect_left(figures.starts, start_ms)
        found: list[Check] = []
        for name in ("entry", "exit", "short_entry", "short_exit"):
            group = getattr(self._dsl, name)
            if group is not None:
                figures.explain(group, name, n, found)
        return found


def refuse(dsl: StrategyDSL) -> None:
    """Documents that need something other than one contract's bars and order flow."""
    if dsl.context.timeframe == "1d":
        raise ValidationError("order flow is checked on bars of 1m to 60m")
    if dsl.option is not None or dsl.options is not None or dsl.premium_breakout is not None:
        raise ValidationError("an option strategy cannot be checked on a gold perpetual")
    if dsl.signal_model is not None:
        raise ValidationError("a built-in signal model is not checked here; only MT5 bots run it")


def span(dsl: StrategyDSL, first_ms: int, end_ms: int) -> int:
    """From when trades are needed to check the bars from `first_ms` on."""
    length = INTERVAL_SECONDS[dsl.context.timeframe] * SECOND
    before = lookback(dsl)
    for _, cond in orderflow_conditions(dsl):
        run = STREAK_BARS if cond.metric == "delta_streak" else cond.params.get("bars", 0)
        before = max(before, int(run) + 1)
    begin = min(first_ms - before * length, first_ms - first_ms % DAY)
    if any(ind.type == "VWAP" for ind in dsl.indicators):
        begin = min(begin, _ist_day(first_ms))
    earliest = end_ms - MAX_SPAN
    return max(begin - begin % length, earliest - earliest % length)


def _ist_day(at_ms: int) -> int:
    return at_ms - (at_ms - IST_MIDNIGHT) % DAY


def evaluate(dsl: StrategyDSL, facts: Facts, first_ms: int, end_ms: int) -> Evaluation:
    """The bars that begin from `first_ms` on and have ended by `end_ms`, oldest first."""
    figures = Figures(dsl, facts, first_ms, end_ms)
    if not figures.candles:
        return Evaluation([], dsl, None)
    values = figures.values
    results = []
    for n in range(bisect_left(figures.starts, first_ms), len(figures.candles)):
        candle, bar = figures.candles[n], figures.bars[n]
        open_now = in_market_sessions(dsl, bar.ts)
        results.append(
            Result(
                start_ms=candle.bar.start_ms,
                end_ms=candle.end_ms,
                close=candle.bar.close,
                complete=candle.complete,
                long_entry=open_now and entry_allowed(dsl, figures.bars, values, n),
                long_exit=exit_met(dsl, values, n),
                short_entry=None
                if dsl.short_entry is None
                else open_now and short_entry_allowed(dsl, figures.bars, values, n),
                short_exit=None if dsl.short_exit is None else short_exit_met(dsl, values, n),
                in_session=open_now and in_session(dsl, bar.ts),
            )
        )
    return Evaluation(results, dsl, figures)


class Figures:
    """The bars with every figure the document names."""

    def __init__(self, dsl: StrategyDSL, facts: Facts, first_ms: int, end_ms: int) -> None:
        self.facts, self.spec = facts, facts.spec
        self._reasons: dict[str, list[str]] = {}
        self._cache: dict[tuple[Any, ...], Any] = {}
        self.length = INTERVAL_SECONDS[dsl.context.timeframe] * SECOND
        self.first_ms = first_ms
        self._begin = span(dsl, first_ms, end_ms)
        self._end = end_ms - end_ms % self.length
        found = self._candles(PROFILE_ROW)[0]
        skip = next((n for n, c in enumerate(found) if c.bar.close is not None), len(found))
        self._skip = skip
        self.candles = found[skip:]
        self.starts = [c.bar.start_ms for c in self.candles]
        self._dsl = dsl

    def _candles(self, size: int) -> tuple[list[Candle], list[dict[int, Volume]]]:
        found: tuple[list[Candle], list[dict[int, Volume]]] = self._once(
            ("candles", size),
            lambda: candles(self.facts.minutes, self._begin, self._end, self.length, size),
        )
        return found

    def _once(self, key: tuple[Any, ...], make: Callable[[], Any]) -> Any:
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    # --- for the rule engine ---

    @cached_property
    def bars(self) -> list[Bar]:
        """A quiet bar stands at the close before it, as in the venue's own candles."""
        out: list[Bar] = []
        for c in self.candles:
            bar, ts = c.bar, datetime.fromtimestamp(c.bar.start_ms / 1000, tz=UTC)
            if bar.open is None or bar.high is None or bar.low is None or bar.close is None:
                last = out[-1].close
                out.append(Bar(ts, last, last, last, last, Decimal(0)))
            else:
                open_, high, low, close = map(self.price, (bar.open, bar.high, bar.low, bar.close))
                out.append(Bar(ts, open_, high, low, close, self.qty(bar.volume)))
        return out

    @cached_property
    def values(self) -> Values:
        """Prices and indicators only where no trade is missing in what they rest on."""
        values = prepare(self._dsl, self.bars)
        whole = [c.complete for c in self.candles]
        for column, series in values["price"].items():
            values["price"][column] = _keep(series, whole)
        for ind in self._dsl.indicators:
            proven = [self._proven(ind, n) for n in range(len(self.candles))]
            for column, series in values[ind.id].items():
                values[ind.id][column] = _keep(series, proven)
        flow: dict[str, list[Decimal | None]] = {}
        since = bisect_left(self.starts, self.first_ms)
        for _, cond in orderflow_conditions(self._dsl):
            if cond.key in flow:
                continue
            measure = MEASURES[cond.metric]
            found = [
                measure(self, cond.params, n) if n >= since else (None, "")
                for n in range(len(self.candles))
            ]
            flow[cond.key] = [value for value, _ in found]
            self._reasons[cond.key] = [why for _, why in found]
        values[ORDERFLOW] = flow
        return values

    def _proven(self, ind: IndicatorSpec, n: int) -> bool:
        if ind.type == "VWAP":
            return self.whole(_ist_day(self.starts[n]), n)
        return self.run_whole(n, bars_for(ind))

    def explain(self, group: Group, path: str, n: int, found: list[Check]) -> None:
        found.append(Check(path, condition_met(group, self.values, n)))
        for i, cond in enumerate(group.conditions):
            at = f"{path}.conditions[{i}]"
            if isinstance(cond, Group):
                self.explain(cond, at, n, found)
            else:
                found.append(self._explain(cond, at, n))

    def _explain(self, cond: Condition, path: str, n: int) -> Check:
        met = condition_met(cond, self.values, n)
        if isinstance(cond, OrderFlow):
            value = self.values[ORDERFLOW][cond.key][n]
            return Check(path, met, value, why=self._reasons[cond.key][n])
        assert not isinstance(cond, Group)
        left, right = (operand_value(side, self.values, n) for side in (cond.left, cond.right))
        why = ""
        if left is None or right is None:
            why = NO_TRADES if not self.candles[n].complete else self._no_indicator(cond)
        elif isinstance(cond, Crossover) and not met:
            if n == 0 or any(
                operand_value(side, self.values, n - 1) is None for side in (cond.left, cond.right)
            ):
                why = "the bar before has no value"
        return Check(path, met, left, right, why)

    def _no_indicator(self, cond: Any) -> str:
        named = [s for s in (cond.left, cond.right) if not isinstance(s, Const)]
        by_id = {ind.id: ind for ind in self._dsl.indicators}
        needs = [by_id[s.split(".")[0]] for s in named if s.split(".")[0] in by_id]
        most = max((bars_for(ind) for ind in needs), default=1)
        if any(ind.type == "VWAP" for ind in needs):
            return "the VWAP needs every trade since 00:00 IST"
        return f"the indicator needs {most} bars with every trade"

    # --- what the measures use ---

    def price(self, ticks: int) -> Decimal:
        return ticks * self.spec.tick_size

    def qty(self, steps: int) -> Decimal:
        return steps * self.spec.step_size

    def whole(self, since_ms: int, n: int) -> bool:
        """Every trade since then, up to the end of the bar."""
        return self.facts.minutes.whole(since_ms, self.candles[n].end_ms)

    def run_whole(self, n: int, count: int) -> bool:
        first = n - count + 1
        return first >= 0 and self.whole(self.starts[first], n)

    def day_start(self, n: int) -> int:
        return self.starts[n] - self.starts[n] % DAY

    def rows(self, size: int, n: int) -> dict[int, Volume]:
        return self._candles(size)[1][self._skip + n]

    def of_day(self, n: int, key: tuple[Any, ...], make: Callable[[int, int], Any]) -> Any:
        """Structure begins anew at 00:00 UTC, so what it says does not hang on where the reading
        began. `make` gets the day's first bar and the one after its last."""
        day = self.day_start(n)
        first, until = bisect_left(self.starts, day), bisect_left(self.starts, day + DAY)
        return self._once((day, *key), lambda: make(first, until))

    def swings(self, n: int, each_side: int) -> list[Swing]:
        found: list[Swing] = self.of_day(
            n, ("swings", each_side), lambda a, b: swings(self.candles[a:b], each_side)
        )
        return found

    def minutes_seen(self, n: int, count: int) -> bool:
        """The proven book was there in every second of the last `count` minutes."""
        end = self.candles[n].end_ms
        marks = (self.facts.marks.get(end - k * MINUTE) for k in range(count))
        return all(mark is not None and mark.seconds >= SECONDS for mark in marks)

    def levels(self, n: int) -> tuple[int, tuple[int, int], Average]:
        """The day's POC row, value area and VWAP at the end of the bar. Only of whole days."""
        found: tuple[int, tuple[int, int], Average] = self._levels[n]
        return found

    @cached_property
    def _levels(self) -> dict[int, tuple[int, tuple[int, int], Average]]:
        out: dict[int, tuple[int, tuple[int, int], Average]] = {}
        first = bisect_left(self.starts, self.first_ms)
        average, volumes, day, done = Average(), dict[int, int](), -1, 0
        for n in range(first, len(self.candles)):
            if self.day_start(n) != day:
                day = done = self.day_start(n)
                average, volumes = Average(), {}
            for part in self.facts.minutes.between(done, self.candles[n].end_ms):
                average.add(part)
                for price, (buy, sell) in part.levels.items():
                    row = price // PROFILE_ROW
                    volumes[row] = volumes.get(row, 0) + buy + sell
            done = self.candles[n].end_ms
            poc, area, now = busiest(volumes), value_area(volumes), average.copy()
            if poc is not None and area is not None and now is not None:
                out[n] = (poc, area, now)
        return out


def _keep(series: Sequence[Decimal | None], proven: Iterable[bool]) -> list[Decimal | None]:
    return [value if ok else None for value, ok in zip(series, proven, strict=True)]


# --- the measures, one for each metric ------------------------------------------------------------

Measure = Callable[[Figures, Params, int], Found]


def _tenth(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), ROUND_HALF_UP)


def _delta(f: Figures, p: Params, n: int) -> Found:
    c = f.candles[n]
    return (f.qty(c.bar.delta), "") if c.complete else (None, NO_TRADES)


def _delta_percent(f: Figures, p: Params, n: int) -> Found:
    c = f.candles[n]
    if not c.complete:
        return None, NO_TRADES
    if not c.bar.volume:
        return None, QUIET
    return _tenth(Decimal(100 * c.bar.delta) / c.bar.volume), ""


def _delta_streak(f: Figures, p: Params, n: int) -> Found:
    sign = 0
    for back in range(n + 1):
        c = f.candles[n - back]
        if not c.complete:
            why = NO_TRADES if not back else "trades are missing in the bars before"
            return None, why
        side = (c.bar.delta > 0) - (c.bar.delta < 0)
        if back and side != sign:
            return Decimal(sign * back), ""
        if not side:
            return NO
        sign = side
    return None, "the bars before are not known"


def _cvd_session(f: Figures, p: Params, n: int) -> Found:
    day = f.day_start(n)
    if not f.whole(day, n):
        return None, NO_DAY
    first = bisect_left(f.starts, day)
    return f.qty(f.candles[n].cvd - (f.candles[first - 1].cvd if first else 0)), ""


def _cvd_change(f: Figures, p: Params, n: int) -> Found:
    count = p["bars"]
    if not f.run_whole(n, count):
        return None, f"trades are missing in the last {count} bars"
    return f.qty(sum(c.bar.delta for c in f.candles[n - count + 1 : n + 1])), ""


def _volume_percentile(f: Figures, p: Params, n: int) -> Found:
    count = p["bars"]
    if not f.run_whole(n, count + 1):
        return None, f"trades are missing in the last {count + 1} bars"
    volume = f.candles[n].bar.volume
    less = sum(c.bar.volume < volume for c in f.candles[n - count : n])
    return _tenth(Decimal(100 * less) / count), ""


def _imbalanced(f: Figures, p: Params, n: int, stacked: bool) -> int:
    least = int((Decimal(p["min_qty"]) / f.spec.step_size).to_integral_value(ROUND_CEILING))
    key = ("imbalances", p["row"], p["ratio"], least, n)
    marks = f._once(key, lambda: imbalances(f.rows(p["row"], n), p["ratio"], least))
    buy = p["side"] == "BUY"
    if stacked:
        wanted = Row.STACKED_BUY if buy else Row.STACKED_SELL
    else:
        wanted = Row.DIAGONAL_BUY if buy else Row.DIAGONAL_SELL
    return sum(bool(mark & wanted) for mark in marks.values())


def _imbalance_count(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    return Decimal(_imbalanced(f, p, n, False)), ""


def _stacked(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    return YES if _imbalanced(f, p, n, True) else NO


def _dom_imbalance(f: Figures, p: Params, n: int) -> Found:
    mark = f.facts.marks.get(f.candles[n].end_ms)
    if mark is None:
        return None, NO_BOOK
    value = mark.imbalance[p["levels"]]
    return value, "" if value is not None else "the order book is not proven that far"


def _spread(f: Figures, p: Params, n: int) -> Found:
    mark = f.facts.marks.get(f.candles[n].end_ms)
    return (None, NO_BOOK) if mark is None else (f.price(mark.ask - mark.bid), "")


def _of_nearest(read: Callable[[Figures, Mark, Standing], Decimal]) -> Measure:
    def measure(f: Figures, p: Params, n: int) -> Found:
        mark = f.facts.marks.get(f.candles[n].end_ms)
        if mark is None:
            return None, NO_BOOK
        walls = [w for w in mark.walls if w.side == p["side"] and w.score >= p["min_score"]]
        if not walls:
            return None, "no such wall stood at the end of this bar"
        middle = mark.bid + mark.ask
        return read(f, mark, min(walls, key=lambda w: abs(2 * w.price - middle))), ""

    return measure


def _wall_event(kind: str) -> Measure:
    def measure(f: Figures, p: Params, n: int) -> Found:
        start, end = f.starts[n], f.candles[n].end_ms
        events = f.facts.events
        for e in events:
            if (
                e.kind.value == kind
                and start < e.at_ms <= end
                and e.side == p["side"]
                and e.score >= p["min_score"]
            ):
                return YES
        forgotten = len(events) == MAX_EVENTS and events[0].at_ms > start
        if forgotten or not f.minutes_seen(n, f.length // MINUTE):
            return None, "the order book was not seen for all of this bar"
        return NO

    return measure


def _above(read: Callable[[Figures, int, int], Decimal]) -> Measure:
    """The close against a level of the day."""

    def measure(f: Figures, p: Params, n: int) -> Found:
        close = f.candles[n].bar.close
        if not f.whole(f.day_start(n), n):
            return None, NO_DAY
        return (None, QUIET) if close is None else (read(f, close, n), "")

    return measure


def _above_vwap(f: Figures, close: int, n: int) -> Decimal:
    average = f.levels(n)[2]
    vwap = Decimal(average.amount) * f.spec.tick_size / average.volume
    digits = Decimal(1).scaleb(-f.spec.price_precision - 2)
    return (f.price(close) - vwap).quantize(digits, ROUND_HALF_UP)


def _above_poc(f: Figures, close: int, n: int) -> Decimal:
    low = f.levels(n)[0] * PROFILE_ROW
    return f.price(max(0, close - low - PROFILE_ROW + 1) + min(0, close - low))


def _above_high(f: Figures, close: int, n: int) -> Decimal:
    return f.price(close - (f.levels(n)[1][1] + 1) * PROFILE_ROW + 1)


def _above_low(f: Figures, close: int, n: int) -> Decimal:
    return f.price(close - f.levels(n)[1][0] * PROFILE_ROW)


def _price_gap(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    least, what, way, end = p["min_gap"], p["event"], p["way"], f.candles[n].end_ms
    found = f.of_day(n, ("gaps", least), lambda a, b: gaps(f.candles[a:b], least))
    times = (
        g.known_ms if what == "NEW" else g.touched_ms if what == "TOUCHED" else g.filled_ms
        for g in found
        if g.way == way
    )
    return YES if end in times else NO


def _break(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    known, end = f.swings(n, p["swing"]), f.candles[n].end_ms
    found = f.of_day(n, ("breaks", p["swing"]), lambda a, b: breaks(f.candles[a:b], known))
    here = [b for b in found if (b.known_ms, b.kind, b.way) == (end, p["kind"], p["way"])]
    if not here:
        return NO
    return YES if here[0].complete else (None, "trades are missing around the swing")


def _divergence(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    known, end = f.swings(n, p["swing"]), f.candles[n].end_ms
    found = f.of_day(n, ("div", p["swing"]), lambda a, b: divergences(f.candles[a:b], known))
    here = [d for d in found if (d.known_ms, d.way) == (end, p["way"])]
    if not here:
        return NO
    return YES if here[0].complete else (None, "trades are missing between the two swings")


def _absorption(f: Figures, p: Params, n: int) -> Found:
    if not f.candles[n].complete:
        return None, NO_TRADES
    end = f.candles[n].end_ms

    def make(a: int, b: int) -> Any:
        rows = [f.rows(ABSORB_ROW, k) for k in range(a, b)]
        return absorptions(f.candles[a:b], rows, ABSORB_ROW, ABSORB_MOVE)

    found = f.of_day(n, ("absorptions",), make)
    return YES if any((a.known_ms, a.side) == (end, p["side"]) for a in found) else NO


def _data_whole(f: Figures, p: Params, n: int) -> Found:
    count = p["minutes"]
    since = f.candles[n].end_ms - count * MINUTE
    return YES if f.whole(since, n) and f.minutes_seen(n, count) else NO


MEASURES: dict[str, Measure] = {
    "delta": _delta,
    "delta_percent": _delta_percent,
    "delta_streak": _delta_streak,
    "cvd_session": _cvd_session,
    "cvd_change": _cvd_change,
    "volume_percentile": _volume_percentile,
    "imbalance_count": _imbalance_count,
    "stacked_imbalance": _stacked,
    "dom_imbalance": _dom_imbalance,
    "spread": _spread,
    "wall_distance": _of_nearest(
        lambda f, m, w: abs(2 * w.price - m.bid - m.ask) * f.spec.tick_size / 2
    ),
    "wall_size": _of_nearest(lambda f, m, w: f.qty(w.qty)),
    "wall_age": _of_nearest(lambda f, m, w: Decimal(w.seconds)),
    "wall_withdrawn": _wall_event("WALL_WITHDRAWN"),
    "wall_replenished": _wall_event("WALL_REPLENISHED"),
    "vwap_distance": _above(_above_vwap),
    "poc_distance": _above(_above_poc),
    "vah_distance": _above(_above_high),
    "val_distance": _above(_above_low),
    "price_gap": _price_gap,
    "structure_break": _break,
    "cvd_divergence": _divergence,
    "absorption": _absorption,
    "data_whole": _data_whole,
}


def begins(results: Sequence[Result], side: str) -> list[Result]:
    """The bars at which the entry rules of a side came to hold: not at the bar before."""
    name = f"{side}_entry"
    return [
        now for before, now in pairwise(results) if getattr(now, name) and not getattr(before, name)
    ]
