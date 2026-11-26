"""Pre-trade risk checks for paper entries (docs/08). Pure: no database access.

The risk engine is authoritative: no signal, strategy, or AI output can bypass these checks.
Checks apply to new entries only. Exits always run, so a kill switch never leaves a position
unprotected (D47).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

RULE_KILL_SWITCH = "KILL_SWITCH"
RULE_MAX_ORDER_QTY = "MAX_ORDER_QTY"
RULE_MAX_NOTIONAL = "MAX_NOTIONAL"
RULE_MAX_OPEN_POSITIONS = "MAX_OPEN_POSITIONS"
RULE_MAX_DAILY_LOSS = "MAX_DAILY_LOSS"
RULE_SIZING = "SIZING"
RULE_DATA_QUALITY = "DATA_QUALITY"
RULE_LOT_SIZE = "LOT_SIZE"
RULE_MARGIN = "MARGIN"
RULE_EXPIRY = "EXPIRY"
ZERO = Decimal("0")


@dataclass(frozen=True)
class RiskLimits:
    kill_switch: bool
    max_order_qty: int
    max_notional: Decimal | None  # None for F&O: margin and free cash bound exposure (D66)
    max_open_positions: int
    other_open_positions: int  # open positions in other instruments on the same account
    lot_size: int = 1
    expiry_blocked: bool = False
    margin_required: Decimal | None = None
    free_cash: Decimal | None = None


@dataclass(frozen=True)
class RiskVerdict:
    rule: str
    reason: str


def check_entry(limits: RiskLimits, qty: int, notional: Decimal) -> RiskVerdict | None:
    """Return the first rule an entry breaks, or None when the entry may be placed."""
    if limits.kill_switch:
        return RiskVerdict(RULE_KILL_SWITCH, "kill switch is on; new entries are blocked")
    if qty > limits.max_order_qty:
        return RiskVerdict(
            RULE_MAX_ORDER_QTY, f"quantity {qty} exceeds the limit of {limits.max_order_qty}"
        )
    if limits.max_notional is not None and notional > limits.max_notional:
        return RiskVerdict(
            RULE_MAX_NOTIONAL, f"notional {notional} exceeds the limit of {limits.max_notional}"
        )
    if limits.other_open_positions + 1 > limits.max_open_positions:
        return RiskVerdict(
            RULE_MAX_OPEN_POSITIONS, f"max open positions ({limits.max_open_positions}) reached"
        )
    if limits.expiry_blocked:
        return RiskVerdict(RULE_EXPIRY, "new entries are blocked this close to expiry")
    if limits.lot_size > 0 and qty % limits.lot_size != 0:
        return RiskVerdict(
            RULE_LOT_SIZE,
            f"quantity {qty} is not a positive multiple of lot size {limits.lot_size}",
        )
    if limits.margin_required is not None:
        cash = ZERO if limits.free_cash is None else limits.free_cash
        if cash < limits.margin_required:
            return RiskVerdict(
                RULE_MARGIN,
                f"free cash {cash} is below required margin {limits.margin_required}",
            )
    return None
