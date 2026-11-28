"""Entry-rule templates and how well each lines up with a list of entries (D109, docs/26).

Pure: no database, no source text. The library is fixed and small on purpose: every extra
candidate makes a chance match more likely, so the number tried is capped and reported.

No look-ahead: a signal on bar s uses only bars up to s (the indicator functions are prefix
consistent and a crossover compares s with s-1), and it can explain an entry only when bar s had
closed before the entry was made, i.e. s is before the bar that holds the entry.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from app.core.time import to_ist
from app.indicators.functions import Series
from app.indicators.registry import OhlcvSeries, compute
from app.strategies.engine import Bar

Direction = Literal["above", "below"]
Tier = Literal["strong", "weak", "none"]

MAX_CANDIDATES = 80  # all sides together; the library below is cut to fit
TOLERANCE_BARS = 2  # a signal may come up to this many bars earlier than the bar before entry
WARMUP_BARS = 300  # bars read before the first trade, so the slow averages have settled
# A rule is proposed only when its matches are far above what chance alone would give. The
# bars are standard deviations above the chance count; they are high because up to
# MAX_CANDIDATES rules are tried and the best is kept.
WEAK_Z = Decimal(4)
WEAK_RECALL = Decimal("0.3")
STRONG_Z = Decimal(6)
STRONG_RECALL = Decimal("0.6")
STRONG_PRECISION = Decimal("0.5")

EMA_PAIRS = ((5, 20), (9, 21), (10, 30), (12, 26), (20, 50))
PRICE_EMA = (9, 20, 50)
PRICE_SMA = (20, 50)
RSI_PERIODS = (7, 14)
RSI_LEVELS = (30, 50, 70)
MACD_SETS = ((12, 26, 9), (8, 17, 9))

_ZERO = Decimal(0)
_ONE = Decimal(1)
_Q = Decimal("0.01")

IndicatorDef = tuple[str, str, tuple[tuple[str, int], ...]]  # (id, type, params)


@dataclass(frozen=True)
class Template:
    """One crossover the rule document can express: `left` crosses `right` (an indicator id, a
    price source or a constant level)."""

    key: str
    left_label: str
    right_label: str
    left: str
    right: str | Decimal
    indicators: tuple[IndicatorDef, ...]


@dataclass(frozen=True)
class Candidate:
    template: Template
    direction: Direction

    @property
    def key(self) -> str:
        return f"{self.template.key}:{self.direction}"

    @property
    def label(self) -> str:
        t = self.template
        return f"{t.left_label} crosses {self.direction} {t.right_label}"

    def mirrored(self) -> Candidate:
        return Candidate(self.template, "below" if self.direction == "above" else "above")

    def condition(self) -> dict[str, Any]:
        t = self.template
        right: Any = {"const": str(t.right)} if isinstance(t.right, Decimal) else t.right
        return {"type": "crossover", "left": t.left, "right": right, "direction": self.direction}

    def indicator_specs(self) -> list[dict[str, Any]]:
        return [
            {"id": ind_id, "type": ind_type, "params": dict(params)}
            for ind_id, ind_type, params in self.template.indicators
        ]


def _ind(ind_type: str, **params: int) -> IndicatorDef:
    suffix = "_".join(str(v) for v in params.values())
    return (f"{ind_type.lower()}{suffix}" if suffix else "vwap1", ind_type, tuple(params.items()))


def templates(timeframe: str) -> list[Template]:
    """The fixed library. VWAP restarts each day, so it is left out for daily bars."""
    out: list[Template] = []
    for fast, slow in EMA_PAIRS:
        a, b = _ind("EMA", period=fast), _ind("EMA", period=slow)
        key = f"ema_cross:{fast}:{slow}"
        out.append(Template(key, f"EMA {fast}", f"EMA {slow}", a[0], b[0], (a, b)))
    for period in PRICE_EMA:
        a = _ind("EMA", period=period)
        out.append(Template(f"close_ema:{period}", "Close", f"EMA {period}", "close", a[0], (a,)))
    for period in PRICE_SMA:
        a = _ind("SMA", period=period)
        out.append(Template(f"close_sma:{period}", "Close", f"SMA {period}", "close", a[0], (a,)))
    for period in RSI_PERIODS:
        a = _ind("RSI", period=period)
        for level in RSI_LEVELS:
            out.append(
                Template(
                    f"rsi:{period}:{level}", f"RSI {period}", str(level), a[0], Decimal(level), (a,)
                )
            )
    for fast, slow, signal in MACD_SETS:
        a = _ind("MACD", fast=fast, slow=slow, signal=signal)
        name = f"MACD {fast}/{slow}/{signal}"
        out.append(
            Template(
                f"macd:{fast}:{slow}:{signal}",
                f"{name} line",
                "its signal line",
                f"{a[0]}.macd",
                f"{a[0]}.signal",
                (a,),
            )
        )
    if timeframe != "1d":
        a = _ind("VWAP")
        out.append(Template("close_vwap", "Close", "VWAP", "close", a[0], (a,)))
    return out


def candidates(timeframe: str, sides: int) -> list[Candidate]:
    """Both directions of every template, cut so that `sides` searches stay within the cap."""
    per_side = MAX_CANDIDATES // max(1, sides)
    full = [Candidate(t, d) for t in templates(timeframe) for d in ("above", "below")]
    return full[:per_side]


class SeriesCache:
    """Indicator values for one bar list, each computed once with the platform's own functions."""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self._data = OhlcvSeries(
            high=[b.high for b in bars],
            low=[b.low for b in bars],
            close=[b.close for b in bars],
            volume=[b.volume for b in bars],
            sessions=[to_ist(b.ts).date() for b in bars],
        )
        self._close: Series = list(self._data.close)
        self._length = len(bars)
        self._cache: dict[str, dict[str, Series]] = {}

    def _operand(self, ref: str | Decimal, template: Template) -> Series:
        if isinstance(ref, Decimal):
            return [ref] * self._length
        if ref == "close":
            return self._close
        ind_id, _, column = ref.partition(".")
        if ind_id not in self._cache:
            _, ind_type, params = next(i for i in template.indicators if i[0] == ind_id)
            self._cache[ind_id] = compute(ind_type, dict(params), self._data)
        return self._cache[ind_id][column or "value"]

    def signals(self, candidate: Candidate) -> list[int]:
        """Bars on which the crossover is true: the same test the rule engine applies."""
        left = self._operand(candidate.template.left, candidate.template)
        right = self._operand(candidate.template.right, candidate.template)
        above = candidate.direction == "above"
        out: list[int] = []
        for i in range(1, self._length):
            cl, cr, pl, pr = left[i], right[i], left[i - 1], right[i - 1]
            if cl is None or cr is None or pl is None or pr is None:
                continue
            if (pl <= pr and cl > cr) if above else (pl >= pr and cl < cr):
                out.append(i)
        return out


@dataclass
class Score:
    events: int  # the bot's entries (or exits) that were compared
    matched: int = 0
    signals: int = 0  # signals in the compared period that the draft would be free to act on
    unmatched_signals: int = 0
    same_bar: int = 0  # unmatched events whose signal came on the event's own bar (not counted)
    lags: dict[int, int] = field(default_factory=dict)  # bars from signal to event -> count
    recall: Decimal = _ZERO
    precision: Decimal = _ZERO
    f1: Decimal = _ZERO
    expected_by_chance: Decimal = _ZERO
    z: Decimal = _ZERO
    tier: Tier = "none"

    def to_public(self) -> dict[str, Any]:
        return {
            "entries": self.events,
            "matched": self.matched,
            "recall": str(self.recall.quantize(_Q)),
            "signals": self.signals,
            "unmatched_signals": self.unmatched_signals,
            "precision": str(self.precision.quantize(_Q)),
            "score": str(self.f1.quantize(_Q)),
            "expected_by_chance": str(self.expected_by_chance.quantize(Decimal("0.1"))),
            "z": str(self.z.quantize(Decimal("0.1"))),
            "same_bar": self.same_bar,
            "lag_bars": {str(lag): count for lag, count in sorted(self.lags.items())},
            "tier": self.tier,
        }


def score(
    signal_bars: Sequence[int],
    event_bars: Sequence[int],
    *,
    allowed: Sequence[bool] | None = None,
    busy: Sequence[bool] | None = None,
    tolerance: int = TOLERANCE_BARS,
) -> Score:
    """Line signals up with events (bar indexes, ascending).

    An event in bar j is explained by an unused signal on a bar from j-1-tolerance to j-1: the
    signal's bar had closed before the event. Each signal explains at most one event. `allowed`
    marks bars on which the draft could act on a signal (its entry session); `busy` marks bars
    on which the bot already held a position, where an unmatched signal is not held against the
    rule. Chance is what the same number of signals, placed at random, would explain.
    """
    result = Score(events=len(event_bars))
    if not event_bars:
        return result
    first, last = max(0, event_bars[0] - 1 - tolerance), event_bars[-1] - 1
    usable = [
        s for s in signal_bars if first <= s <= last and (allowed is None or allowed[s])
    ]
    in_range = set(s for s in signal_bars if first <= s <= event_bars[-1])
    used: set[int] = set()
    pointer = 0
    unmatched_events: list[int] = []
    for j in event_bars:
        low, high = j - 1 - tolerance, j - 1
        while pointer < len(usable) and usable[pointer] < low:
            pointer += 1
        k = pointer
        while k < len(usable) and usable[k] in used:
            k += 1
        if k < len(usable) and usable[k] <= high:  # the earliest free signal: a maximum matching
            used.add(usable[k])
            result.lags[j - usable[k]] = result.lags.get(j - usable[k], 0) + 1
        else:
            unmatched_events.append(j)
    result.matched = len(used)
    result.same_bar = sum(1 for j in unmatched_events if j in in_range)
    extra = [s for s in usable if s not in used and not (busy is not None and busy[s])]
    result.unmatched_signals = len(extra)
    result.signals = result.matched + len(extra)

    events = Decimal(result.events)
    result.recall = Decimal(result.matched) / events
    if result.signals:
        result.precision = Decimal(result.matched) / Decimal(result.signals)
    if result.recall + result.precision > 0:
        result.f1 = 2 * result.recall * result.precision / (result.recall + result.precision)

    bars_in_period = sum(
        1 for s in range(first, last + 1) if allowed is None or allowed[s]
    )
    if bars_in_period and usable:
        rate = min(_ONE, Decimal(len(usable)) / Decimal(bars_in_period))
        chance = _ONE - (_ONE - rate) ** (tolerance + 1)  # a random event has a signal in reach
        result.expected_by_chance = events * chance
        spread = (events * chance * (_ONE - chance)).sqrt()
        if spread > 0:
            result.z = (Decimal(result.matched) - result.expected_by_chance) / spread
    if (
        result.z >= STRONG_Z
        and result.recall >= STRONG_RECALL
        and result.precision >= STRONG_PRECISION
    ):
        result.tier = "strong"
    elif result.z >= WEAK_Z and result.recall >= WEAK_RECALL:
        result.tier = "weak"
    return result
