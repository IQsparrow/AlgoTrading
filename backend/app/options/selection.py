"""Strike and expiry selection. Uses only the decision-bar close and that bar's date.

ATM is the strike step nearest the decision close (half up). ATM+n / ATM-n move by n steps.
Expiry kinds use the configured weekday and the holiday calendar. A later bar is never an input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.fno.expiry import monthly_expiries, resolve_expiry

Right = Literal["CE", "PE"]
ExpiryKind = Literal["CURRENT_WEEK", "NEXT_WEEK", "CURRENT_MONTH"]
_MONEYNESS = re.compile(r"^ATM([+-][1-9]\d*)?$")


@dataclass(frozen=True)
class Selection:
    right: Right
    moneyness: str
    expiry_kind: ExpiryKind


@dataclass(frozen=True)
class OptionContract:
    underlying: str
    right: Right
    strike: Decimal
    expiry: date
    symbol: str

    def to_json(self) -> dict[str, str]:
        return {
            "underlying": self.underlying,
            "right": self.right,
            "strike": format_strike(self.strike),
            "expiry": self.expiry.isoformat(),
            "symbol": self.symbol,
        }

    @classmethod
    def from_json(cls, data: dict[str, str]) -> OptionContract:
        return cls(
            underlying=data["underlying"],
            # stored JSON holds a plain str; the value was written from a CE/PE literal
            right=data["right"],  # type: ignore[arg-type]
            strike=Decimal(data["strike"]),
            expiry=date.fromisoformat(data["expiry"]),
            symbol=data["symbol"],
        )


def parse_moneyness(text: str) -> int:
    if not _MONEYNESS.match(text):
        raise ValueError("moneyness must be ATM, ATM+n, or ATM-n")
    if text == "ATM":
        return 0
    return int(text[3:])


def format_strike(strike: Decimal) -> str:
    text = format(strike, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def option_symbol(underlying: str, expiry: date, right: str, strike: Decimal) -> str:
    return f"{underlying}-OPT-{right}-{expiry.isoformat()}-{format_strike(strike)}"


def atm_strike(spot: Decimal, step: Decimal) -> Decimal:
    if spot <= 0 or step <= 0:
        raise ValueError("spot and strike step must be positive")
    steps = (spot / step).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    strike = steps * step
    if strike <= 0:
        raise ValueError("ATM strike is not positive")
    return strike


def strike_from_spot(spot: Decimal, step: Decimal, moneyness: str) -> Decimal:
    offset = parse_moneyness(moneyness)
    strike = atm_strike(spot, step) + step * Decimal(offset)
    if strike <= 0:
        raise ValueError("selected strike is not positive")
    return strike


def _weekly_on_or_after(day: date, weekday: int) -> date:
    cursor = day
    while cursor.weekday() != weekday:
        cursor += timedelta(days=1)
    expiry = resolve_expiry(cursor)
    if expiry < day:
        cursor += timedelta(days=7)
        expiry = resolve_expiry(cursor)
    return expiry


def expiry_for(kind: str, trade_date: date, weekday: int) -> date:
    """Expiry known from the calendar on `trade_date`. No price input."""
    if kind not in ("CURRENT_WEEK", "NEXT_WEEK", "CURRENT_MONTH"):
        raise ValueError("expiry must be CURRENT_WEEK, NEXT_WEEK, or CURRENT_MONTH")
    if kind == "CURRENT_MONTH":
        start = trade_date.replace(day=1)
        found = [
            item
            for item in monthly_expiries(start, start + timedelta(days=70), weekday)
            if item >= trade_date
        ]
        if not found:
            raise ValueError("no monthly expiry on or after the decision date")
        return found[0]
    current = _weekly_on_or_after(trade_date, weekday)
    if kind == "CURRENT_WEEK":
        return current
    cursor = current + timedelta(days=1)
    while cursor.weekday() != weekday:
        cursor += timedelta(days=1)
    nxt = resolve_expiry(cursor)
    if nxt <= current:
        cursor += timedelta(days=7)
        nxt = resolve_expiry(cursor)
    return nxt


def select_contract(
    underlying: str,
    spot: Decimal,
    trade_date: date,
    selection: Selection,
    *,
    step: Decimal,
    weekday: int,
) -> OptionContract:
    """Resolve one contract. `spot` must be the decision bar's close. Nothing later is accepted."""
    strike = strike_from_spot(spot, step, selection.moneyness)
    expiry = expiry_for(selection.expiry_kind, trade_date, weekday)
    return OptionContract(
        underlying=underlying,
        right=selection.right,
        strike=strike,
        expiry=expiry,
        symbol=option_symbol(underlying, expiry, selection.right, strike),
    )
