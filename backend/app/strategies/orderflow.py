"""What an order-flow condition of a rule document may use (schema 1.7, OF-1001).

A condition names a metric, its parameters and, for a number, a comparison. This module only
describes and checks them; `app/orderflow/rules.py` finds the figures. Engines without order-flow
data call `refuse_orderflow`.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from app.core.errors import ValidationError
from app.strategies.dsl import Group, OrderFlow, StrategyDSL
from app.strategies.issues import ValidationIssue

MAX_NUMBER = Decimal("1000000")
SECTIONS = ("entry", "exit", "short_entry", "short_exit")


@dataclass(frozen=True)
class Choice:
    value: str | int
    label: str


@dataclass(frozen=True)
class Param:
    """`choices` empty: a number of 0 or more, written as text."""

    id: str
    label: str
    default: str | int
    choices: tuple[Choice, ...] = ()


@dataclass(frozen=True)
class Metric:
    id: str
    label: str
    group: str
    help: str
    kind: Literal["number", "yes_no"] = "number"
    unit: str = ""  # "base": the contract's base asset; "price": its quote asset
    params: tuple[Param, ...] = ()
    low: Decimal = -MAX_NUMBER
    high: Decimal = MAX_NUMBER
    start: str = "0"  # the value a new condition starts with


def _numbers(id_: str, label: str, default: int, unit: str, *values: int) -> Param:
    return Param(
        id_, label, default, tuple(Choice(v, f"{v}{unit if v != 1 else unit[:-1]}") for v in values)
    )


_WAY = (Choice("UP", "Up"), Choice("DOWN", "Down"))
_TRADED = Param("side", "Side", "BUY", (Choice("BUY", "Buyers"), Choice("SELL", "Sellers")))
_WALL = Param("side", "Wall", "BID", (Choice("BID", "Buy wall"), Choice("ASK", "Sell wall")))
_SCORE = Param(
    "min_score",
    "Score from",
    0,
    (Choice(0, "Any"), Choice(40, "40"), Choice(60, "60"), Choice(80, "80")),
)
_IMBALANCE = (
    _TRADED,
    _numbers("row", "Price row", 10, " ticks", 1, 5, 10, 50, 100),
    _numbers("ratio", "Times the other side", 3, "", 2, 3, 4, 5, 10),
    Param("min_qty", "Smallest quantity", "0"),
)
_SWING = _numbers("swing", "Bars around a swing", 3, "", 2, 3, 5, 10)
_ZERO, _HUNDRED = Decimal(0), Decimal(100)

TRADES, BOOK, WALLS = "Buying and selling", "Order book", "Walls"
PROFILE, STRUCTURE, DATA = "Volume profile and VWAP", "Gaps and structure", "Data"

METRICS: dict[str, Metric] = {
    m.id: m
    for m in (
        Metric("delta", "Delta", TRADES, "Bought minus sold in the bar.", unit="base"),
        Metric(
            "delta_percent",
            "Delta %",
            TRADES,
            "Delta as a share of the bar's volume, -100 to 100.",
            unit="%",
            low=-_HUNDRED,
            high=_HUNDRED,
            start="20",
        ),
        Metric(
            "delta_streak",
            "Delta trend",
            TRADES,
            "Bars in a row with the same side ahead: 3 is three bars of buying, -3 of selling.",
            unit="bars",
            start="3",
        ),
        Metric(
            "cvd_session",
            "CVD of the day",
            TRADES,
            "Bought minus sold since 00:00 UTC (05:30 IST).",
            unit="base",
        ),
        Metric(
            "cvd_change",
            "CVD change",
            TRADES,
            "Bought minus sold over the last bars.",
            unit="base",
            params=(_numbers("bars", "Over", 5, " bars", 3, 5, 10, 20, 60),),
        ),
        Metric(
            "volume_percentile",
            "Volume rank",
            TRADES,
            "Share of the earlier bars that had less volume, 0 to 100.",
            unit="%",
            params=(_numbers("bars", "Compared with", 60, " bars", 20, 60, 100),),
            low=_ZERO,
            high=_HUNDRED,
            start="90",
        ),
        Metric(
            "imbalance_count",
            "Imbalanced prices",
            TRADES,
            "Price rows of the bar where one side traded several times the other (diagonally).",
            unit="rows",
            params=_IMBALANCE,
            low=_ZERO,
            start="3",
        ),
        Metric(
            "stacked_imbalance",
            "Stacked imbalance",
            TRADES,
            "Three or more imbalanced price rows of one side next to each other.",
            "yes_no",
            params=_IMBALANCE,
        ),
        Metric(
            "dom_imbalance",
            "Order book imbalance",
            BOOK,
            "Resting bids against asks at the end of the bar, from -1 (asks) to 1 (bids).",
            params=(_numbers("levels", "Best", 10, " prices", 5, 10, 20),),
            low=Decimal(-1),
            high=Decimal(1),
            start="0.2",
        ),
        Metric("spread", "Spread", BOOK, "Best ask minus best bid.", unit="price", low=_ZERO),
        Metric(
            "wall_distance",
            "Distance to the nearest wall",
            WALLS,
            "From the middle price to the wall. Not met when no such wall stands.",
            unit="price",
            params=(_WALL, _SCORE),
            low=_ZERO,
            start="1",
        ),
        Metric(
            "wall_size",
            "Size of the nearest wall",
            WALLS,
            "What rests there at the end of the bar.",
            unit="base",
            params=(_WALL, _SCORE),
            low=_ZERO,
            start="100",
        ),
        Metric(
            "wall_age",
            "Age of the nearest wall",
            WALLS,
            "Seconds it has stood out, as far as the app has seen it.",
            unit="seconds",
            params=(_WALL, _SCORE),
            low=_ZERO,
            start="60",
        ),
        Metric(
            "wall_withdrawn",
            "A wall was withdrawn",
            WALLS,
            "In the bar, a wall lost a quarter or more, mostly without trades.",
            "yes_no",
            params=(_WALL, _SCORE),
        ),
        Metric(
            "wall_replenished",
            "A wall was refilled",
            WALLS,
            "In the bar, a quarter or more came back after trades took it.",
            "yes_no",
            params=(_WALL, _SCORE),
        ),
        Metric(
            "vwap_distance",
            "Price minus VWAP",
            PROFILE,
            "Close minus the day's VWAP. Below it the figure is negative.",
            unit="price",
        ),
        Metric(
            "poc_distance",
            "Price minus POC",
            PROFILE,
            "Close minus the price row that traded the most today; 0 inside that row.",
            unit="price",
        ),
        Metric(
            "vah_distance",
            "Price minus value area high",
            PROFILE,
            "Close minus the upper end of today's value area.",
            unit="price",
        ),
        Metric(
            "val_distance",
            "Price minus value area low",
            PROFILE,
            "Close minus the lower end of today's value area.",
            unit="price",
        ),
        Metric(
            "price_gap",
            "Price gap (fair value gap)",
            STRUCTURE,
            "In the bar, a gap appeared, was touched for the first time, or was filled.",
            "yes_no",
            params=(
                Param(
                    "event",
                    "What",
                    "TOUCHED",
                    (
                        Choice("NEW", "Appeared"),
                        Choice("TOUCHED", "First touched"),
                        Choice("FILLED", "Filled"),
                    ),
                ),
                Param("way", "Gap", "UP", _WAY),
                _numbers("min_gap", "From", 5, " ticks", 1, 5, 10, 20, 50, 100),
            ),
        ),
        Metric(
            "structure_break",
            "Break of structure",
            STRUCTURE,
            "The bar closed beyond the last swing: with the trend (BOS) or against it (CHoCH).",
            "yes_no",
            params=(
                Param("kind", "Kind", "BOS", (Choice("BOS", "BOS"), Choice("CHOCH", "CHoCH"))),
                Param("way", "Direction", "UP", _WAY),
                _SWING,
            ),
        ),
        Metric(
            "cvd_divergence",
            "Divergence candidate",
            STRUCTURE,
            "Known in this bar: a new price extreme without one in the CVD. Up: at two lows.",
            "yes_no",
            params=(Param("way", "Speaks for", "UP", _WAY), _SWING),
        ),
        Metric(
            "absorption",
            "Absorption candidate",
            STRUCTURE,
            "Known in this bar: much volume of one side at a price that hardly went on.",
            "yes_no",
            params=(_TRADED,),
        ),
        Metric(
            "data_whole",
            "Data is whole",
            DATA,
            "Every trade and every second of the order book was seen over this time.",
            "yes_no",
            params=(_numbers("minutes", "For the last", 5, " minutes", 1, 5, 15, 60),),
        ),
    )
}


def catalogue() -> list[dict[str, Any]]:
    return [
        {
            **asdict(m),
            "params": [asdict(p) for p in m.params],
            "low": str(m.low),
            "high": str(m.high),
        }
        for m in METRICS.values()
    ]


def conditions(group: Group, path: str) -> Iterator[tuple[str, OrderFlow]]:
    for i, cond in enumerate(group.conditions):
        at = f"{path}.conditions[{i}]"
        if isinstance(cond, Group):
            yield from conditions(cond, at)
        elif isinstance(cond, OrderFlow):
            yield at, cond


def orderflow_conditions(dsl: StrategyDSL) -> list[tuple[str, OrderFlow]]:
    """Every order-flow condition with its path."""
    groups = ((name, getattr(dsl, name)) for name in SECTIONS)
    return [found for name, group in groups if group for found in conditions(group, name)]


class OrderFlowUnsupported(ValidationError):
    """The strategy has order-flow conditions, and this engine has no order-flow data."""

    code = "ORDERFLOW_UNSUPPORTED"


def refuse_orderflow(dsl: StrategyDSL, where: str) -> None:
    """Called by every engine without order-flow data, before anything else is done."""
    found = orderflow_conditions(dsl)
    if found:
        raise OrderFlowUnsupported(
            f"this strategy uses order-flow conditions, which only OrderFlow can check; {where} "
            "has no order-flow data",
            details={"metrics": sorted({c.metric for _, c in found}), "where": where},
        )


def check_orderflow(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    found = orderflow_conditions(dsl)
    if not found:
        return
    for path, cond in found:
        errors.extend(ValidationIssue(f"{path}.{at}", text) for at, text in _problems(cond))
    together = "cannot be combined with order-flow conditions, which read a gold perpetual"
    if dsl.context.timeframe == "1d":
        errors.append(
            ValidationIssue("context.timeframe", "order-flow conditions need bars of 1m to 60m")
        )
    if dsl.option is not None:
        errors.append(ValidationIssue("option", f"an option selector {together}"))
    if dsl.options is not None:
        errors.append(ValidationIssue("options", f"option legs {together}"))
    if dsl.risk.partial_exits is not None:
        errors.append(ValidationIssue("risk.partial_exits", f"partial exits {together}"))


def _problems(cond: OrderFlow) -> Iterator[tuple[str, str]]:
    metric = METRICS.get(cond.metric)
    if metric is None:
        yield "metric", f"unknown order-flow metric '{cond.metric}'"
        return
    known = {p.id: p for p in metric.params}
    for name in cond.params:
        if name not in known:
            yield f"params.{name}", f"{metric.label} has no parameter '{name}'"
    for name, param in known.items():
        value = cond.params.get(name)
        if value is None:
            yield f"params.{name}", f"{param.label} is missing"
        elif param.choices:
            if not any(type(value) is type(c.value) and value == c.value for c in param.choices):
                allowed = ", ".join(str(c.value) for c in param.choices)
                yield f"params.{name}", f"{param.label} must be one of: {allowed}"
        elif not _number(value):
            yield f"params.{name}", f"{param.label} must be a number of 0 or more"
    if metric.kind == "yes_no":
        if cond.op is not None or cond.value is not None:
            yield "op", f"{metric.label} is a yes or no condition; it has no comparison"
        return
    if cond.op is None:
        yield "op", "choose how to compare"
    if cond.value is None:
        yield "value", "type a number"
    elif not metric.low <= cond.value <= metric.high:
        yield "value", f"must be from {metric.low} to {metric.high}"


def _number(value: str | int) -> bool:
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return number.is_finite() and 0 <= number <= MAX_NUMBER
