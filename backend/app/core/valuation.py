"""Account equity from cash and open positions. Shared by the backtest and paper accounts (D70).

Notional positions (equity): cash was debited by the purchase, so the holding adds back its signed
mark value. Margin positions (F&O): cash was debited only the margin and costs, so the holding adds
back the blocked margin plus unrealized P&L. The notional is never added on top of cash.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

ZERO = Decimal("0")


@dataclass(frozen=True)
class OpenValue:
    signed_qty: int  # positive for long, negative for short
    entry_price: Decimal
    mark: Decimal
    margin: Decimal = ZERO  # blocked margin; zero for notional positions


def position_value(p: OpenValue) -> Decimal:
    if p.margin > 0:
        return p.margin + p.signed_qty * (p.mark - p.entry_price)
    return p.signed_qty * p.mark


def account_equity(cash: Decimal, positions: Iterable[OpenValue]) -> Decimal:
    return cash + sum((position_value(p) for p in positions), ZERO)
