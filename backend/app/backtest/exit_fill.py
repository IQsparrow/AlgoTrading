"""Stop and target fill prices (D83), shared by the backtest simulator and the paper engine.

A stop, once touched, is a market order: it fills at the worse of the level and the bar price. A
target is a limit order: it fills at the better of the level and the bar price. The bar price is
the bar open in the backtest; in paper-live it is the bid (long) or ask (short) for an option leg,
read from the last quote inside the bar. A stop whose bar price is already past the level is a
gap-through and is recorded in the exit reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

STOP = "STOP"
TARGET = "TARGET"
GAP_THROUGH_TAG = " (gap through)"


@dataclass(frozen=True)
class ExitFill:
    price: Decimal
    gap_through: bool


def exit_fill(kind: str, *, long_position: bool, level: Decimal, bar_price: Decimal) -> ExitFill:
    if kind == STOP:
        if long_position:
            return ExitFill(min(level, bar_price), bar_price < level)
        return ExitFill(max(level, bar_price), bar_price > level)
    if kind == TARGET:
        if long_position:
            return ExitFill(max(level, bar_price), False)
        return ExitFill(min(level, bar_price), False)
    raise ValueError("kind must be STOP or TARGET")


def exit_reason(base: str, gap_through: bool) -> str:
    return base + GAP_THROUGH_TAG if gap_through else base
