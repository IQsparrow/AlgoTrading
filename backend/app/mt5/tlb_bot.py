"""The Trendline Breaker as a bot's signal source (docs/29 section 14.7).

Pure shaping of the model's output for the bot engine: which entries the last closed bar made,
and, in "limit_at_line" mode, where a limit order should rest during the next bar. The engine
sends the orders (through the one order function); nothing here touches the database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from app.db.models import Candle, Mt5Symbol
from app.mt5 import clean
from app.mt5.tlb import bid_bars, params_of, tick_of
from app.strategies.dsl import SignalModel
from app.strategies.trendline_breaker import TlbResult, TrendlineBreaker

TLB_WINDOW = 1500  # bars the model reads: the same as the chart overlay, so they agree
ZERO = Decimal(0)


@dataclass(frozen=True)
class Entry:
    side: str  # buy | sell
    line: Decimal
    stop: Decimal
    line_target: Decimal


@dataclass(frozen=True)
class Limit:
    """Where a resting limit order belongs during the next bar."""

    side: str
    price: Decimal
    stop: Decimal
    target: Decimal


@dataclass
class Analysis:
    shown: dict[str, Any]
    entries: list[Entry] = field(default_factory=list)
    limits: dict[str, Limit] = field(default_factory=dict)
    result: TlbResult | None = None


def _round(value: Decimal, tick: Decimal, rounding: str) -> Decimal:
    return (value / tick).to_integral_value(rounding=rounding) * tick


def to_side(side: str) -> str:
    return "buy" if side == "long" else "sell"


def analyze(model: SignalModel, sym: Mt5Symbol, candles: list[Candle], step: timedelta) -> Analysis:
    """Run the model over the stored closed bars up to the one that just closed."""
    series, _spreads = bid_bars(candles)
    tick = tick_of(sym)
    machine = TrendlineBreaker(tick, params_of(model))
    for bar in series:
        machine.step(bar)
    result = machine.finish()
    last = result.bars[-1]
    next_time = series[-1].time + int(step.total_seconds())
    shown: dict[str, Any] = {"close": clean.show(series[-1].close)}
    for name, view in (("resistance", last.resistance), ("support", last.support)):
        shown[name] = (
            view.state
            if view.state == "none" or view.price is None
            else f"{view.state} at {clean.show(view.price.quantize(tick, ROUND_HALF_UP))}"
        )
    shown["events"] = ", ".join(
        f"{e.kind} {e.side}" + ("" if e.price is None else f" {clean.show(e.price.quantize(tick))}")
        for e in last.events
    )
    analysis = Analysis(shown=shown, result=result)
    for e in last.events:
        if (
            e.kind == "entry"
            and e.price is not None
            and e.stop is not None
            and e.target is not None
        ):
            analysis.entries.append(Entry(to_side(e.side), e.price, e.stop, e.target))
    rr = model.risk_reward
    for side, view in (("long", last.resistance), ("short", last.support)):
        if view.state != "broken" or view.line is None or view.stop is None:
            continue
        price = view.line.price_at(next_time)
        risk = (price - view.stop) if side == "long" else (view.stop - price)
        if risk <= ZERO:
            continue  # the line has moved through the stop: the model will drop it
        reach = rr * risk
        target = price + reach if side == "long" else price - reach
        buy = side == "long"
        rounding = ROUND_FLOOR if buy else ROUND_CEILING
        analysis.limits[to_side(side)] = Limit(
            to_side(side),
            _round(price, tick, ROUND_HALF_UP),
            _round(view.stop, tick, rounding),
            _round(target, tick, rounding),
        )
    return analysis


def market_levels(
    model: SignalModel, entry: Entry, ref: Decimal, sym: Mt5Symbol
) -> tuple[Decimal, Decimal, Decimal] | str:
    """(stop loss, take profit, stop distance) for a market order at `ref` (the ask for a buy, the
    bid for a sell), or why there is none. A stop is rounded away from the price, a target toward
    it. "fill": target = fill +/- risk_reward * the distance from the fill to the stop; "line": the
    model's own target price."""
    tick = tick_of(sym)
    buy = entry.side == "buy"
    rounding = ROUND_FLOOR if buy else ROUND_CEILING
    stop = _round(entry.stop, tick, rounding)
    distance = (ref - stop) if buy else (stop - ref)
    if distance <= ZERO:
        return "the price is already beyond the model's stop"
    if model.max_chase is not None and abs(ref - entry.line) > model.max_chase * distance:
        return (
            f"the price is {clean.show(abs(ref - entry.line).quantize(tick))} from the line, "
            f"more than max_chase {clean.show(model.max_chase)} stop distances"
        )
    if model.target_basis == "line":
        target = entry.line_target
    else:
        reach = model.risk_reward * distance
        target = ref + reach if buy else ref - reach
    return stop, _round(target, tick, rounding), distance


def limit_distance(limit: Limit) -> Decimal:
    return abs(limit.price - limit.stop)
