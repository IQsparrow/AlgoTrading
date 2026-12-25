"""Bar-by-bar rule engine for Strategy DSL v1 (docs/06, docs/16). Pure: no database access.

Rules for each bar i use only values at bars <= i (crossovers compare i with i-1). Indicators are
computed from the bars passed in, and every indicator is prefix-consistent, so the signal at bar
i is the same whether the caller supplies bars up to i or the full history. Bar replay relies on
this.

Position model (long-only, Phase 1): flat -> ENTER_LONG when entry rules hold and the bar is inside
the session filter; long -> EXIT when exit rules hold. Signals are stamped at the bar close. Fill
timing and costs are modelled by the backtest/paper engines (docs/07), not here.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, time
from decimal import Decimal
from typing import Literal

from app.core.time import to_ist
from app.indicators.registry import OhlcvSeries, compute, normalize_params
from app.strategies.dsl import (
    Compare,
    Condition,
    Const,
    Crossover,
    Group,
    IndicatorSpec,
    Operand,
    OrderFlow,
    SessionFilter,
    StrategyDSL,
    split_reference,
)

SignalType = Literal["ENTER_LONG", "EXIT", "ENTER_SHORT", "EXIT_SHORT"]

_COMPARE: dict[str, Callable[[Decimal, Decimal], bool]] = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
}

# values[source][column] -> per-bar series. Price sources live under "price".
Values = dict[str, dict[str, list[Decimal | None]]]
# Order-flow figures live under this source, by `OrderFlow.key`; a yes is 1 and a no is 0. Only
# `app/orderflow/rules.py` fills it in. It cannot be the id of an indicator.
ORDERFLOW = "@orderflow"


@dataclass(frozen=True)
class Bar:
    ts: datetime  # bar open time, UTC-aware
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class Signal:
    index: int
    ts: datetime
    type: SignalType
    reason: str


def build_values(dsl: StrategyDSL, bars: Sequence[Bar]) -> Values:
    data = OhlcvSeries(
        high=[b.high for b in bars],
        low=[b.low for b in bars],
        close=[b.close for b in bars],
        volume=[b.volume for b in bars],
        sessions=[to_ist(b.ts).date() for b in bars],
    )
    values: Values = {
        "price": {
            "open": [b.open for b in bars],
            "high": [b.high for b in bars],
            "low": [b.low for b in bars],
            "close": [b.close for b in bars],
            "volume": [b.volume for b in bars],
        }
    }
    for ind in dsl.indicators:
        values[ind.id] = compute(ind.type, normalize_params(ind.type, ind.params), data)
    return values


def operand_value(operand: Operand, values: Values, i: int) -> Decimal | None:
    if isinstance(operand, Const):
        return operand.const
    source, column = split_reference(operand)
    return values[source][column][i]


def condition_met(cond: Condition, values: Values, i: int) -> bool:
    if isinstance(cond, Group):
        return _group(cond, values, i)
    if isinstance(cond, OrderFlow):
        if ORDERFLOW not in values:  # an engine that forgot to refuse the document
            raise ValueError("order-flow conditions cannot be checked without order-flow data")
        found = values[ORDERFLOW][cond.key][i]
        if found is None:
            return False
        if cond.op is None or cond.value is None:
            return found != 0
        return _COMPARE[cond.op](found, cond.value)
    if isinstance(cond, Compare):
        left = operand_value(cond.left, values, i)
        right = operand_value(cond.right, values, i)
        if left is None or right is None:  # warm-up: a condition on missing data is False
            return False
        return _COMPARE[cond.op](left, right)
    if isinstance(cond, Crossover):
        if i == 0:
            return False
        cur_left = operand_value(cond.left, values, i)
        cur_right = operand_value(cond.right, values, i)
        prev_left, prev_right = (
            operand_value(cond.left, values, i - 1),
            operand_value(cond.right, values, i - 1),
        )
        if cur_left is None or cur_right is None or prev_left is None or prev_right is None:
            return False
        if cond.direction == "above":
            return prev_left <= prev_right and cur_left > cur_right
        return prev_left >= prev_right and cur_left < cur_right
    raise TypeError(f"unsupported condition {type(cond).__name__}")


def _group(group: Group, values: Values, i: int) -> bool:
    results = (condition_met(c, values, i) for c in group.conditions)
    return all(results) if group.op == "AND" else any(results)


def bars_for(ind: IndicatorSpec) -> int:
    """Bars an indicator needs before its value can be trusted: the period for a plain average,
    three times the period for a smoothed one. VWAP needs its day, which this does not count."""
    p = normalize_params(ind.type, ind.params)
    if ind.type == "SMA":
        return p["period"]
    if ind.type == "MACD":
        return 3 * p["slow"] + p["signal"]
    return 3 * p["period"] if ind.type in ("EMA", "RSI", "ATR") else 1


def lookback(dsl: StrategyDSL) -> int:
    return max([2, *map(bars_for, dsl.indicators)])


def _in_session(ts: datetime, session: SessionFilter | None) -> bool:
    if session is None:
        return True
    local = to_ist(ts).time()
    return time.fromisoformat(session.start) <= local < time.fromisoformat(session.end)


def _check_ascending(bars: Sequence[Bar]) -> None:
    for prev, cur in zip(bars, bars[1:], strict=False):
        if cur.ts <= prev.ts:
            raise ValueError("bars must be strictly ascending by ts")


def prepare(dsl: StrategyDSL, bars: Sequence[Bar]) -> Values:
    """Validate ordering and build indicator values once for a bar series.

    The value at index i depends only on bars[: i + 1], so a caller that replays bar by bar may read
    `values` at index i without seeing later bars (the backtest relies on this; see tests).
    """
    _check_ascending(bars)
    return build_values(dsl, bars)


def entry_allowed(dsl: StrategyDSL, bars: Sequence[Bar], values: Values, i: int) -> bool:
    """True when flat-state entry rules hold at bar i (session filter and entry group)."""
    return _in_session(bars[i].ts, dsl.context.session_filter) and _group(dsl.entry, values, i)


def in_session(dsl: StrategyDSL, ts: datetime) -> bool:
    """True when a bar opening at `ts` is inside the strategy's entry session filter."""
    return _in_session(ts, dsl.context.session_filter)


def exit_met(dsl: StrategyDSL, values: Values, i: int) -> bool:
    """True when the exit group holds at bar i (only meaningful while long)."""
    return _group(dsl.exit, values, i)


def short_entry_allowed(dsl: StrategyDSL, bars: Sequence[Bar], values: Values, i: int) -> bool:
    """True when flat-state short entry rules hold. v1.0 strategies have no short group, so this
    is False."""
    if dsl.short_entry is None:
        return False
    return _in_session(bars[i].ts, dsl.context.session_filter) and _group(
        dsl.short_entry, values, i
    )


def short_exit_met(dsl: StrategyDSL, values: Values, i: int) -> bool:
    """True when the short exit group holds. v1.0 has no short exit, so this is False."""
    if dsl.short_exit is None:
        return False
    return _group(dsl.short_exit, values, i)


def evaluate(dsl: StrategyDSL, bars: Sequence[Bar]) -> list[Signal]:
    """Emit signals for every bar, in time order. Deterministic.

    v1.0 documents have no short groups, so the output is the long-only sequence. If both a long
    and a short entry are true on the same bar, neither is taken.
    """
    if not bars:
        return []
    values = prepare(dsl, bars)
    signals: list[Signal] = []
    position: str | None = None
    for i, bar in enumerate(bars):
        if position is None:
            long_ok = entry_allowed(dsl, bars, values, i)
            short_ok = short_entry_allowed(dsl, bars, values, i)
            if long_ok and short_ok:
                continue
            if long_ok:
                signals.append(Signal(i, bar.ts, "ENTER_LONG", "entry rules satisfied"))
                position = "LONG"
            elif short_ok:
                signals.append(Signal(i, bar.ts, "ENTER_SHORT", "short entry rules satisfied"))
                position = "SHORT"
        elif position == "LONG" and exit_met(dsl, values, i):
            signals.append(Signal(i, bar.ts, "EXIT", "exit rules satisfied"))
            position = None
        elif position == "SHORT" and short_exit_met(dsl, values, i):
            signals.append(Signal(i, bar.ts, "EXIT_SHORT", "short exit rules satisfied"))
            position = None
    return signals
