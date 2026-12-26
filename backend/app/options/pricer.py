"""Turn an underlying bar into an option premium. No second price path (D53).

The contract is chosen from the decision bar. Later bars only reprice that contract.
On the expiry date the premium is the intrinsic value, so the expiry close is the settlement.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN
from app.core.time import IST, as_utc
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
SECONDS_PER_DAY = 86400
# Floor on time left before settlement, so the premium stays positive until the last bar.
MIN_TIME_SECONDS = 60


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


def expiry_instant(expiry: date) -> datetime:
    """Settlement instant: 15:30 IST on the expiry date."""
    return IST.localize(datetime.combine(expiry, SESSION_CLOSE))


def session_open(day: date) -> datetime:
    """Chain snapshot instant for a trade date: 09:15 IST on that date."""
    return IST.localize(datetime.combine(day, SESSION_OPEN))


def year_fraction(at: datetime, expiry: date) -> Decimal:
    """Years from `at` to the expiry instant, on the configured year basis.

    Zero at or after settlement. Before settlement it is floored at one minute.
    """
    remaining = expiry_instant(expiry) - as_utc(at)
    if remaining <= timedelta(0):
        return ZERO
    seconds = max(remaining // timedelta(seconds=1), MIN_TIME_SECONDS)
    return Decimal(seconds) / (Decimal(SECONDS_PER_DAY) * rate("year_basis"))


class OptionPricer:
    """Prices one underlying. `select` sees only the close and date it is given."""

    def __init__(
        self,
        underlying: str,
        *,
        selector: Selection | None = None,
        pinned: OptionContract | None = None,
        step: Decimal | None = None,
        rights: tuple[str, ...] | None = None,
    ) -> None:
        if (selector is None) == (pinned is None):
            raise ValueError("set a selector or a pinned contract, not both")
        self.underlying = underlying
        self.selector = selector
        self.pinned = pinned
        # The rights this run may trade. A premium breakout watches both; others trade one.
        own = selector.right if selector is not None else pinned.right if pinned else ""
        self.rights: tuple[str, ...] = rights or (own,)
        self.step = step if step is not None else strike_step(underlying)
        self.weekday = expiry_weekday(underlying)
        self.rate = risk_free_rate()
        self.dividend = dividend_yield(underlying)
        self.vol = placeholder_iv(underlying)

    def select(self, decision_close: Decimal, decision_date: date) -> OptionContract:
        if self.pinned is not None:
            return self.pinned
        assert self.selector is not None
        return self.select_as(self.selector, decision_close, decision_date)

    def select_as(
        self, selection: Selection, decision_close: Decimal, decision_date: date
    ) -> OptionContract:
        """Resolve a contract for a selection other than the run's own (premium breakout)."""
        return select_contract(
            self.underlying,
            decision_close,
            decision_date,
            selection,
            step=self.step,
            weekday=self.weekday,
        )

    def premium(self, spot: Decimal, at: datetime, contract: OptionContract) -> Decimal:
        """Premium at bar time `at`. Intrinsic from the expiry instant (15:30 IST) on."""
        if as_utc(at) >= expiry_instant(contract.expiry):
            return settlement(contract.right, contract.strike, spot)
        return _tick(
            bs_price(
                spot,
                contract.strike,
                year_fraction(at, contract.expiry),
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
        at: datetime,
        contract: OptionContract,
    ) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        """Premium OHLC. A put's high is at the underlying low. Uses only this bar."""
        o = self.premium(open_, at, contract)
        h = self.premium(high, at, contract)
        lo = self.premium(low, at, contract)
        c = self.premium(close, at, contract)
        if contract.right == "PE":
            return o, max(h, lo), min(h, lo), c
        return o, max(o, h, lo, c), min(o, h, lo, c), c
