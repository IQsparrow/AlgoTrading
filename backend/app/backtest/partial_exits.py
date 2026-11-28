"""Partial exits (D111, docs/28): the pure arithmetic. The replay loop in `simulator.py` calls
these; nothing here touches cash.

A step closes a share of the ORIGINAL quantity, rounded DOWN to whole lots, when the price has
moved a set distance in the trade's favour. The distance is measured exactly like a target and
the level is rounded to the tick the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, Decimal

from app.backtest.costs import CostBreakdown
from app.strategies.dsl import PartialExits
from app.strategies.engine import Values

HUNDRED = Decimal("100")
PAISA = Decimal("0.01")
STOP_AT_ENTRY_HIT = "stop at entry hit"


def step_reason(number: int) -> str:
    return f"partial exit {number}"


@dataclass(frozen=True)
class Step:
    number: int  # 1-based position of the step in the rule document
    level: Decimal
    qty: int


def _to_tick(value: Decimal, tick: Decimal, *, up: bool) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR) * tick


def plan_steps(
    partial: PartialExits,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    *,
    fill: Decimal,
    stop: Decimal,
    target: Decimal | None,
    qty: int,
    lot: int,
    long_position: bool,
    tick: Decimal,
) -> tuple[list[Step], list[str]]:
    """The steps a new position will take, nearest first, and the reasons others are skipped.

    Uses only the entry fill, the entry stop and target, and the ATR of the signal bar: the same
    inputs the target uses, so nothing later than the decision is read."""
    per_unit = abs(fill - stop)
    steps: list[Step] = []
    skipped: list[str] = []
    last_level: Decimal | None = None
    for number, spec in enumerate(partial.steps, start=1):
        label = f"step {number} ({spec.close_percent}%)"
        if spec.method == "rr":
            distance = spec.value * per_unit
        elif spec.method == "percent":
            distance = fill * spec.value / HUNDRED
        elif spec.method == "points":
            distance = spec.value
        else:
            atr = values[atr_id]["value"][signal_index] if atr_id is not None else None
            if atr is None:
                skipped.append(f"{label} skipped: no ATR value at the signal bar")
                continue
            distance = spec.value * atr
        level = (
            _to_tick(fill + distance, tick, up=True)
            if long_position
            else _to_tick(fill - distance, tick, up=False)
        )
        step_qty = int(Decimal(qty) * spec.close_percent / HUNDRED / lot) * lot
        if step_qty <= 0:
            skipped.append(f"{label} skipped: it rounds down to zero lots of {lot}")
            continue
        if last_level is not None and (
            level <= last_level if long_position else level >= last_level
        ):
            skipped.append(f"{label} skipped: its level is not farther than the step before it")
            continue
        if target is not None and (level >= target if long_position else level <= target):
            skipped.append(f"{label} skipped: its level is at or beyond the target")
            continue
        steps.append(Step(number=number, level=level, qty=step_qty))
        last_level = level
    return steps, skipped


def touched(step: Step, *, long_position: bool, high: Decimal, low: Decimal) -> bool:
    return high >= step.level if long_position else low <= step.level


def split_money(amount: Decimal, part_qty: int, whole_qty: int) -> Decimal:
    """The share of `amount` that belongs to `part_qty` of `whole_qty`, rounded DOWN to the paisa.
    The caller keeps `amount - share` for the rest, so the shares always add up exactly."""
    if part_qty >= whole_qty:
        return amount
    return (amount * part_qty / whole_qty).quantize(PAISA, rounding=ROUND_DOWN)


def split_costs(
    costs: CostBreakdown, part_qty: int, whole_qty: int
) -> tuple[CostBreakdown, CostBreakdown]:
    """Entry costs were charged once for the whole position. Each partial close takes its share
    by quantity, item by item; the remainder stays with what is still open."""
    part = CostBreakdown(
        brokerage=split_money(costs.brokerage, part_qty, whole_qty),
        stt=split_money(costs.stt, part_qty, whole_qty),
        exchange_txn=split_money(costs.exchange_txn, part_qty, whole_qty),
        sebi_fee=split_money(costs.sebi_fee, part_qty, whole_qty),
        stamp_duty=split_money(costs.stamp_duty, part_qty, whole_qty),
        gst=split_money(costs.gst, part_qty, whole_qty),
    )
    rest = CostBreakdown(
        brokerage=costs.brokerage - part.brokerage,
        stt=costs.stt - part.stt,
        exchange_txn=costs.exchange_txn - part.exchange_txn,
        sebi_fee=costs.sebi_fee - part.sebi_fee,
        stamp_duty=costs.stamp_duty - part.stamp_duty,
        gst=costs.gst - part.gst,
    )
    return part, rest
