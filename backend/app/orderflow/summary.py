"""The order flow in one small table of named figures, for the AI analyst (OF-1101).

Everything is counted here, from the same figures the rules use, up to the end of the last finished
bar. The model gets this table and nothing else: no events, no book. A figure that rests on missing
data has no value and says why.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.core.errors import AppError
from app.core.time import to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.orderflow.flow import SECOND
from app.orderflow.marks import LEVELS, Standing
from app.orderflow.profile import Part, profile
from app.orderflow.rules import (
    MEASURES,
    NO_BOOK,
    NO_DAY,
    PROFILE_ROW,
    SECONDS,
    Check,
    Evaluation,
    Facts,
    Figures,
    Found,
    begins,
)
from app.orderflow.structure import breaks, divergences, gaps
from app.orderflow.walls import Kind, WallEvent
from app.strategies.dsl import (
    Compare,
    Condition,
    Const,
    Crossover,
    Group,
    Operand,
    OrderFlow,
    StrategyDSL,
)
from app.strategies.orderflow import METRICS, SECTIONS

BARS = 12  # the stretch the table describes
GAP_TICKS = 5
SWING = 3
MAX_LISTED = 3
MAX_RULES = 40

PRICE, FLOW, FOOTPRINT = "Price", "Delta and CVD", "Footprint"
BOOK, WALLS, PROFILE = "Order book", "Walls", "Volume profile and VWAP"
GAPS, STRUCTURE, RULES, DATA = "Price gaps", "Structure", "Your strategy", "Data"

_OPS = {
    ">": "is above",
    ">=": "is at or above",
    "<": "is below",
    "<=": "is at or below",
    "==": "equals",
}
_SECTION = {
    "entry": "Long entry rules",
    "exit": "Long exit rules",
    "short_entry": "Short entry rules",
    "short_exit": "Short exit rules",
}


class NotReadable(AppError):
    """There is nothing sound to describe, so nothing is described."""

    code = "ORDERFLOW_NOT_READABLE"
    http_status = 409


@dataclass(frozen=True)
class Fact:
    id: str
    group: str
    label: str
    value: str | None
    why: str = ""  # why there is no value


def document(timeframe: str) -> StrategyDSL:
    """Names the figures that need earlier bars, so that the reading reaches back far enough."""

    def cond(metric: str, **params: Any) -> dict[str, Any]:
        shape = {"type": "orderflow", "metric": metric, "op": ">", "value": "0"}
        return shape | {"params": params}

    needs = [cond("volume_percentile", bars=60), cond("cvd_change", bars=20)]
    group = {"type": "group", "op": "OR", "conditions": needs}
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.7",
            "meta": {"name": "summary"},
            "context": {"timeframe": timeframe},
            "indicators": [],
            "entry": group,
            "exit": group,
            "risk": {
                "position_sizing": {"method": "percent_capital", "value": "1"},
                "stop_loss": {"method": "percent", "value": "1"},
            },
        }
    )


def clock(at_ms: int) -> str:
    return f"{to_ist(datetime.fromtimestamp(at_ms / 1000, tz=UTC)):%H:%M}"


def _count(number: int | Decimal, one: str) -> str:
    return f"{number} {one}{'' if abs(number) == 1 else 's'}"


class _Table:
    def __init__(self, facts: Facts, timeframe: str, end_ms: int) -> None:
        self.length = INTERVAL_SECONDS[timeframe] * SECOND
        self.first_ms, self.end_ms = end_ms - BARS * self.length, end_ms
        self.facts, self.spec = facts, facts.spec
        self.f = Figures(document(timeframe), facts, self.first_ms, end_ms)
        if not self.f.candles or self.f.candles[-1].end_ms != end_ms:
            raise NotReadable("No finished bar with trades yet. Try again when one has ended.")
        self.n = len(self.f.candles) - 1
        if not self.f.candles[self.n].complete:
            raise NotReadable(
                "Trades are missing in the last bar, so there is nothing sound to explain. "
                "Choose a shorter bar, or wait for the next one."
            )
        self.close = self.f.bars[self.n].close
        # The bars of the stretch; fewer when the data begins later.
        self.shown = [n for n in range(self.n + 1) if self.f.starts[n] >= self.first_ms]
        self.out: list[Fact] = []

    # --- helpers ---

    def add(self, id_: str, group: str, label: str, value: str | None, why: str = "") -> None:
        self.out.append(Fact(id_, group, label, value, "" if value is not None else why))

    def money(self, value: Decimal | int) -> str:
        amount = value * self.spec.tick_size if isinstance(value, int) else value
        return f"{amount:f} {self.spec.quote_asset}"

    def ounces(self, value: Decimal | int) -> str:
        amount = value * self.spec.step_size if isinstance(value, int) else value
        return f"{amount:f} ounces"

    def measure(self, metric: str, n: int | None = None, **params: Any) -> Found:
        return MEASURES[metric](self.f, params, self.n if n is None else n)

    def figure(
        self,
        id_: str,
        group: str,
        label: str,
        found: Found,
        text: Callable[[Decimal], str] = str,
    ) -> None:
        value, why = found
        self.add(id_, group, label, None if value is None else text(value), why)

    def whole(self) -> bool:
        return len(self.shown) == BARS and self.f.run_whole(self.n, BARS)

    # --- the groups ---

    def price(self) -> None:
        f, text = self.f, self.spec.price_text
        self.add("price_close", PRICE, "Close of the last bar", self.money(self.close))
        missing = f"trades are missing in the last {BARS} bars"
        if self.whole():
            bars = [f.bars[n] for n in self.shown]
            self.add(
                "price_change",
                PRICE,
                f"Change over the last {BARS} bars",
                self.money(self.close - bars[0].open),
            )
            low, high = min(b.low for b in bars), max(b.high for b in bars)
            self.add(
                "price_range",
                PRICE,
                f"Lowest and highest price of the last {BARS} bars",
                f"{low:f} to {high:f}",
            )
        else:
            self.add("price_change", PRICE, f"Change over the last {BARS} bars", None, missing)
        for n in self.shown:
            c = f.candles[n]
            id_ = f"bar_{clock(c.bar.start_ms).replace(':', '')}"
            label = f"Bar {clock(c.bar.start_ms)} to {clock(c.end_ms)}"
            if not c.complete:
                self.add(id_, PRICE, label, None, "trades are missing in this bar")
                continue
            close = "no trade" if c.bar.close is None else f"close {text(c.bar.close)}"
            self.add(
                id_,
                PRICE,
                label,
                f"{close}; volume {f.qty(c.bar.volume)}, delta {f.qty(c.bar.delta)} ounces",
            )

    def flow(self) -> None:
        self.figure("delta", FLOW, "Delta of the last bar", self.measure("delta"), self.ounces)
        self.figure(
            "delta_percent",
            FLOW,
            "Delta as a share of the last bar's volume",
            self.measure("delta_percent"),
            lambda v: f"{v} %",
        )

        def run(v: Decimal) -> str:
            if not v:
                return "no side was ahead in the last bar"
            side = "bought" if v > 0 else "sold"
            return f"{_count(abs(v), 'bar')} in a row with more {side}"

        self.figure("delta_run", FLOW, "Run of one side", self.measure("delta_streak"), run)
        for count in (5, 20):
            self.figure(
                f"cvd_{count}",
                FLOW,
                f"CVD change over the last {count} bars",
                self.measure("cvd_change", bars=count),
                self.ounces,
            )
        self.figure(
            "cvd_day",
            FLOW,
            "CVD since 05:30 IST (00:00 UTC)",
            self.measure("cvd_session"),
            self.ounces,
        )
        self.figure(
            "volume_rank",
            FLOW,
            "Share of the 60 bars before with less volume than the last one",
            self.measure("volume_percentile", bars=60),
            lambda v: f"{v} %",
        )

    def footprint(self) -> None:
        for side, name in (("BUY", "buying"), ("SELL", "selling")):
            params = {"side": side, "row": 10, "ratio": 3, "min_qty": "0"}
            counts = [
                (self.measure("imbalance_count", n, **params)[0], n)
                for n in self.shown
                if self.f.candles[n].complete
            ]
            stacked = [n for _, n in counts if self.measure("stacked_imbalance", n, **params)[0]]
            total = sum(int(value or 0) for value, _ in counts)
            when = ", ".join(clock(self.f.starts[n]) for n in stacked[-MAX_LISTED:])
            self.add(
                f"imbalance_{side.lower()}",
                FOOTPRINT,
                f"Price rows with 3 times more {name} than the other side",
                f"{int(counts[-1][0] or 0)} in the last bar, {total} in "
                f"{_count(len(counts), 'whole bar')}",
            )
            self.add(
                f"stacked_{side.lower()}",
                FOOTPRINT,
                f"Bars with 3 or more such rows of {name} together",
                f"{len(stacked)}" + (f", the latest beginning {when}" if when else ""),
            )

    def book(self) -> None:
        for levels in LEVELS:
            self.figure(
                f"book_{levels}",
                BOOK,
                f"Resting bids against asks, best {levels} prices, -1 (asks) to 1 (bids)",
                self.measure("dom_imbalance", levels=levels),
            )
        self.figure("spread", BOOK, "Spread", self.measure("spread"), self.money)

    def walls(self) -> None:
        mark = self.facts.marks.get(self.end_ms)
        for side, name in (("BID", "buy"), ("ASK", "sell")):
            label = f"Nearest {name} wall"
            if mark is None:
                self.add(f"wall_{name}", WALLS, label, None, NO_BOOK)
            else:
                middle = mark.bid + mark.ask
                standing = [w for w in mark.walls if w.side == side]
                nearest = sorted(standing, key=lambda w: abs(2 * w.price - middle))[:1]
                strong = sorted(standing, key=lambda w: -w.score)[:1]
                self._wall(f"wall_{name}", label, nearest, middle)
                if strong != nearest:
                    self._wall(f"wall_{name}_strong", f"Strongest {name} wall", strong, middle)
            self._events(side, name)

    def _wall(self, id_: str, label: str, walls: list[Standing], middle: int) -> None:
        if not walls:
            self.add(id_, WALLS, label, "none stands")
            return
        wall = walls[0]
        away = abs(2 * wall.price - middle) * self.spec.tick_size / 2
        self.add(
            id_,
            WALLS,
            label,
            f"{self.ounces(wall.qty)} at {self.spec.price_text(wall.price)}, {self.money(away)} "
            f"from the middle price, seen for {wall.seconds} seconds, score {wall.score}",
        )

    def _events(self, side: str, name: str) -> None:
        """What became of the walls of one side in the stretch, as far as the book was seen."""
        label = f"What {name} walls did in the last {BARS} bars"
        seen, wanted = self._book_seconds()
        if not seen:
            self.add(f"wall_{name}_events", WALLS, label, None, "the order book was not seen")
            return
        part = "" if seen == wanted else f"; the book was seen for {seen} of {wanted} seconds"
        mine = [
            e
            for e in self.facts.events
            if e.side == side and self.first_ms < e.at_ms <= self.end_ms
        ]

        def of(kind: Kind) -> int:
            return sum(e.kind is kind for e in mine)

        def total(read: Callable[[WallEvent], int]) -> str:
            return self.ounces(sum(map(read, mine)))

        self.add(
            f"wall_{name}_events",
            WALLS,
            label,
            f"{of(Kind.CREATED)} new, {of(Kind.REDUCED)} reduced by trades, "
            f"{of(Kind.WITHDRAWN)} withdrawn, {of(Kind.REPLENISHED)} refilled, "
            f"{of(Kind.MIGRATED)} moved, {of(Kind.EXPIRED)} ended{part}",
        )
        self.add(
            f"wall_{name}_change",
            WALLS,
            f"How {name} walls got smaller in the last {BARS} bars",
            f"{total(lambda e: e.changes.traded)} traded, "
            f"{total(lambda e: e.changes.withdrawn)} withdrawn, "
            f"{total(lambda e: e.changes.unexplained)} not known{part}",
        )

    def _book_seconds(self) -> tuple[int, int]:
        """Seconds of the stretch in which the order book was seen, and how many it has."""
        seen = sum(
            min(mark.seconds, SECONDS)
            for at, mark in self.facts.marks.items()
            if self.first_ms < at <= self.end_ms
        )
        return seen, BARS * self.length // SECOND

    def levels(self) -> None:
        day = self.f.day_start(self.n)
        self._profile("day", "since 05:30 IST", day, self.f.whole(day, self.n), NO_DAY)
        why = f"trades are missing in the last {BARS} bars"
        self._profile("stretch", f"of the last {BARS} bars", self.first_ms, self.whole(), why)

    def _profile(self, id_: str, what: str, since: int, whole: bool, why: str) -> None:
        parts: Iterable[Part] = self.facts.minutes.between(since, self.end_ms) if whole else ()
        found = profile(parts, PROFILE_ROW)
        if found.poc is None or found.value is None:
            self.add(f"levels_{id_}", PROFILE, f"VWAP, POC and value area {what}", None, why)
            return
        text = self.spec.price_text
        digits = Decimal(1).scaleb(-self.spec.price_precision)
        vwap = (found.average.amount * self.spec.tick_size / found.average.volume).quantize(digits)

        def against(level: Decimal) -> str:
            gap = self.close - level
            if not gap:
                return "the close is at it"
            return f"the close is {self.money(abs(gap))} {'above' if gap > 0 else 'below'}"

        self.add(f"vwap_{id_}", PROFILE, f"VWAP {what}", f"{vwap:f}, {against(vwap)}")
        low = found.poc * PROFILE_ROW
        self.add(
            f"poc_{id_}",
            PROFILE,
            f"Price row that traded most (POC) {what}",
            f"{text(low)} to {text(low + PROFILE_ROW - 1)}",
        )
        bottom = found.value[0] * PROFILE_ROW
        top = (found.value[1] + 1) * PROFILE_ROW - 1
        size = self.spec.tick_size
        place = (
            "above" if self.close > top * size else "below" if self.close < bottom * size else "in"
        )
        self.add(
            f"area_{id_}",
            PROFILE,
            f"Value area (70 % of the volume) {what}",
            f"{text(bottom)} to {text(top)}, the close is {place} it",
        )

    def gaps(self) -> None:
        f, text = self.f, self.spec.price_text
        found = f.of_day(self.n, ("gaps", GAP_TICKS), lambda a, b: gaps(f.candles[a:b], GAP_TICKS))
        left = [g for g in found if g.state != "FILLED"]
        close = self.close / self.spec.tick_size
        for id_, name, side in (
            ("gap_above", "above", [g for g in left if g.left[0] > close]),
            ("gap_below", "below", [g for g in left if g.left[1] < close]),
        ):
            nearest = min(side, key=lambda g: abs(g.left[0] + g.left[1] - 2 * close), default=None)
            value = "none"
            if nearest is not None:
                state = "not touched yet" if nearest.state == "OPEN" else "partly filled"
                value = (
                    f"{text(nearest.left[0])} to {text(nearest.left[1])}, "
                    f"left by a move {nearest.way.lower()}, known at {clock(nearest.known_ms)}, "
                    f"{state}"
                )
                if not nearest.certain:
                    value += "; trades are missing since, so more of it may be filled"
            self.add(id_, GAPS, f"Nearest open price gap {name} the close", value)

        def within(times: Iterable[int | None]) -> int:
            return sum(t is not None and self.first_ms < t <= self.end_ms for t in times)

        self.add(
            "gap_events",
            GAPS,
            f"Price gaps in the last {BARS} bars",
            f"{within(g.known_ms for g in found)} new, "
            f"{within(g.touched_ms for g in found)} touched for the first time, "
            f"{within(g.filled_ms for g in found)} filled",
        )

    def structure(self) -> None:
        f, text = self.f, self.spec.price_text
        known = f.swings(self.n, SWING)
        found = f.of_day(self.n, ("breaks", SWING), lambda a, b: breaks(f.candles[a:b], known))
        last = found[-1] if found else None
        value = "none"
        if last is not None:
            how = "with the trend (BOS)" if last.kind == "BOS" else "against the trend (CHoCH)"
            value = (
                f"{last.way.lower()} {how}, beyond {text(last.price)}, known at "
                f"{clock(last.known_ms)}{'' if last.complete else '; trades are missing around it'}"
            )
        self.add("structure_break", STRUCTURE, "Latest break of structure since 05:30 IST", value)
        div = f.of_day(self.n, ("div", SWING), lambda a, b: divergences(f.candles[a:b], known))
        self._listed(
            "divergence",
            "Divergence candidates between price and CVD",
            [
                f"at two {'lows' if d.way == 'UP' else 'highs'}, known at {clock(d.known_ms)}"
                for d in div
                if d.complete and d.known_ms > self.first_ms
            ],
        )
        # Asked bar by bar, so the figure is the one a rule would read.
        for side, name in (("BUY", "buying"), ("SELL", "selling")):
            self._listed(
                f"absorption_{side.lower()}",
                f"Absorption candidates: much {name}, and the price hardly went on",
                [
                    f"known at {clock(f.candles[n].end_ms)}"
                    for n in self.shown
                    if self.measure("absorption", n, side=side)[0]
                ],
            )

    def _listed(self, id_: str, label: str, found: Sequence[str]) -> None:
        shown = "; ".join(found[-MAX_LISTED:])
        self.add(id_, STRUCTURE, f"{label}, last {BARS} bars", shown or "none")

    def data(self) -> None:
        whole = sum(self.f.candles[n].complete for n in self.shown)
        self.add(
            "data_trades",
            DATA,
            "Bars in which every trade was seen",
            f"{whole} of the last {BARS}",
        )
        seen, wanted = self._book_seconds()
        self.add(
            "data_book",
            DATA,
            "Time in which the order book was seen",
            f"{seen} of {wanted} seconds",
        )
        day = self.f.whole(self.f.day_start(self.n), self.n)
        self.add(
            "data_day",
            DATA,
            "Every trade since 05:30 IST was seen",
            "yes" if day else "no, so there are no figures of the whole day",
        )


def build(facts: Facts, timeframe: str, end_ms: int) -> list[Fact]:
    """`end_ms`: the end of the last finished bar."""
    table = _Table(facts, timeframe, end_ms)
    table.price()
    table.flow()
    table.footprint()
    table.book()
    table.walls()
    table.levels()
    table.gaps()
    table.structure()
    table.data()
    return table.out


# --- a strategy's rules ---------------------------------------------------------------------------


def rule_words(cond: Condition, dsl: StrategyDSL) -> str:
    if isinstance(cond, Group):
        return "all of the next rules" if cond.op == "AND" else "any of the next rules"

    def side(operand: Operand) -> str:
        if isinstance(operand, Const):
            return str(operand.const)
        id_, _, output = operand.partition(".")
        known = next((i for i in dsl.indicators if i.id == id_), None)
        if known is None:
            return operand
        params = " ".join(str(v) for v in known.params.values())
        return " ".join(part for part in (known.type, params, output) if part)

    if isinstance(cond, Crossover):
        return f"{side(cond.left)} crosses {cond.direction} {side(cond.right)}"
    if isinstance(cond, Compare):
        return f"{side(cond.left)} {_OPS[cond.op]} {side(cond.right)}"
    metric = METRICS[cond.metric]
    chosen = []
    for param in metric.params:
        value = cond.params.get(param.id, param.default)
        label = next((c.label for c in param.choices if c.value == value), str(value))
        if param.id != "min_qty" or value != "0":
            chosen.append(f"{param.label.lower()} {label.lower()}")
    name = f"{metric.label} ({', '.join(chosen)})" if chosen else metric.label
    return name if cond.op is None else f"{name} {_OPS[cond.op]} {cond.value}"


def _walk(group: Group, path: str) -> Iterable[tuple[str, Condition]]:
    for i, cond in enumerate(group.conditions):
        at = f"{path}.conditions[{i}]"
        yield at, cond
        if isinstance(cond, Group):
            yield from _walk(cond, at)


def strategy_facts(dsl: StrategyDSL, found: Evaluation) -> list[Fact]:
    """The rules of a saved version at its own last finished bar, in words, with their readings."""
    if not found.results:
        return [Fact("rules", RULES, "The rules", None, "no finished bar with trades yet")]
    last = found.results[-1]
    out = [
        Fact(
            "rules_bar",
            RULES,
            "Bar the rules were checked on",
            f"{dsl.context.timeframe} bar that ended at {clock(last.end_ms)}"
            f"{'' if last.in_session else ', outside the entry times'}",
        )
    ]
    checks = {c.path: c for c in found.checks(last.start_ms)}
    number = 0
    for section in SECTIONS:
        group = getattr(dsl, section)
        if group is None:
            continue
        name = _SECTION[section]
        met = "met" if checks[section].met else "not met"
        how = "all needed" if group.op == "AND" else "any is enough"
        out.append(Fact(f"rules_{section}", RULES, f"{name} ({how})", met))
        for path, cond in _walk(group, section):
            number += 1
            if number <= MAX_RULES:
                words = f"{name}: {rule_words(cond, dsl)}"
                yes_no = isinstance(cond, OrderFlow) and cond.op is None
                out.append(_rule(f"rule_{number}", words, checks[path], yes_no))
    if number > MAX_RULES:
        out.append(
            Fact("rules_more", RULES, "Rules left out of this table", f"{number - MAX_RULES}")
        )
    for side in ("long", "short"):
        if getattr(dsl, "entry" if side == "long" else "short_entry") is None:
            continue
        times = [clock(r.end_ms) for r in begins(found.results, side)]
        out.append(
            Fact(
                f"rules_{side}_times",
                RULES,
                f"When the {side} entry rules came to hold, last {len(found.results)} bars",
                ", ".join(times[-MAX_LISTED:]) or "at no bar",
            )
        )
    return out


def _rule(id_: str, label: str, check: Check, yes_no: bool) -> Fact:
    met = "met" if check.met else "not met"
    if check.why:
        return Fact(id_, RULES, label, None, f"{check.why}; so it counts as not met")
    if check.value is None or yes_no:
        return Fact(id_, RULES, label, met)
    against = "" if check.other is None else f" against {_short(check.other)}"
    return Fact(id_, RULES, label, f"{met}, reading {_short(check.value)}{against}")


def _short(value: Decimal) -> str:
    """An indicator's long tail is cut."""
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -4:
        value = value.quantize(Decimal("0.0001"))
    return f"{value:f}"
