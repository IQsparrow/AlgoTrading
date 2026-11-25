"""Turn an underlying bar into an option premium. No second price path (D53).

The contract is chosen from the decision bar. Later bars only reprice that contract.
On the expiry date the premium is the intrinsic value, so the expiry close is the settlement.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.fno.rates import (
    dividend_yield,
    expiry_weekday,
    placeholder_iv,
    rate,
    risk_free_rate,
    strike_step,
)
from app.options.pricing import bs_price
from app.options.selection import OptionContract, Selection, select_contract

ZERO = Decimal(0)


def settlement(right: str, strike: Decimal, spot: Decimal) -> Decimal:
    """ITM intrinsic, else 0. OTM expires worthless."""
    if right == "CE":
        value = spot - strike
    elif right == "PE":
        value = strike - spot
    else:
        raise ValueError("right must be CE or PE")
    if value <= 0:
        return ZERO
    return _tick(value)


def _tick(value: Decimal) -> Decimal:
    if value <= 0:
        return ZERO
    tick = rate("tick_size")
    steps = (value / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return steps * tick


def _year_fraction(bar_date: date, expiry: date) -> Decimal:
    days = (expiry - bar_date).days
    if days <= 0:
        return ZERO
    return Decimal(days) / rate("year_basis")


class OptionPricer:
    """Prices one underlying. `select` sees only the close and date it is given."""

    def __init__(
        self,
        underlying: str,
        *,
        selector: Selection | None = None,
        pinned: OptionContract | None = None,
    ) -> None:
        if (selector is None) == (pinned is None):
            raise ValueError("set a selector or a pinned contract, not both")
        self.underlying = underlying
        self.selector = selector
        self.pinned = pinned
        self.step = strike_step(underlying)
        self.weekday = expiry_weekday(underlying)
        self.rate = risk_free_rate()
        self.dividend = dividend_yield(underlying)
        self.vol = placeholder_iv(underlying)

    def select(self, decision_close: Decimal, decision_date: date) -> OptionContract:
        if self.pinned is not None:
            return self.pinned
        assert self.selector is not None
        return select_contract(
            self.underlying,
            decision_close,
            decision_date,
            self.selector,
            step=self.step,
            weekday=self.weekday,
        )

    def premium(self, spot: Decimal, bar_date: date, contract: OptionContract) -> Decimal:
        if bar_date >= contract.expiry:
            return settlement(contract.right, contract.strike, spot)
        return _tick(
            bs_price(
                spot,
                contract.strike,
                _year_fraction(bar_date, contract.expiry),
                self.rate,
                self.dividend,
                self.vol,
                contract.right,
            )
        )

    def ohlc(
        self,
        open_: Decimal,
        high: Decimal,
        low: Decimal,
        close: Decimal,
        bar_date: date,
        contract: OptionContract,
    ) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        """Premium OHLC. A put's high is at the underlying low. Uses only this bar."""
        o = self.premium(open_, bar_date, contract)
        h = self.premium(high, bar_date, contract)
        lo = self.premium(low, bar_date, contract)
        c = self.premium(close, bar_date, contract)
        if contract.right == "PE":
            return o, max(h, lo), min(h, lo), c
        return o, max(o, h, lo, c), min(o, h, lo, c), c
