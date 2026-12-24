"""A broker symbol's own terms for a backtest (docs/29 section 11.4, D130). Pure: no database.

The built-in pairs follow one rule (profit in the quote currency, swap in pips). A broker's
symbol says how its profit and swap are worked out: `calc_mode` and `swap_mode` are MetaTrader
enums, stored as the bridge reports them. Only the modes below are supported; any other mode is
refused by name, never guessed. Money is Decimal throughout.

Calculation modes (MetaQuotes `ENUM_SYMBOL_CALC_MODE`; checked against the stored symbols of the
owner's demo account: crypto, shares and oil report 2, indices 3, "Forex Exotic" 5):
  0 FOREX, 5 FOREX_NO_LEVERAGE, 2 CFD, 3 CFDINDEX, 4 CFDLEVERAGE:
      profit = (exit - entry) x contract_size x lots, in `currency_profit`.
  1 FUTURES: profit = (exit - entry) / tick_size x tick_value x lots. `tick_value` is in the
      account's deposit currency (the symbol reports it in the terminal's account currency).
Swap modes (`ENUM_SYMBOL_SWAP_MODE`), charged per night held:
  0 disabled; 1 points: swap x point x contract_size x lots in `currency_profit`;
  2 base currency, 3 margin currency: swap x lots in that currency;
  4 account (deposit) currency: swap x lots;
  5 annual interest on the current price, 6 annual interest on the open price (a 360-day year):
      price x contract_size x lots x (swap / 100) / 360 in `currency_profit`. Mode 5 uses the
      price when the swap is settled (the exit, or the bar being marked), not each night's price.
A positive swap is a credit and a negative one a charge, as the broker reports it.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal
from typing import Any

from app.core.errors import ValidationError

CALC_FOREX = 0
CALC_FUTURES = 1
CALC_CFD = 2
CALC_CFDINDEX = 3
CALC_CFDLEVERAGE = 4
CALC_FOREX_NO_LEVERAGE = 5

CALC_NAMES = {
    CALC_FOREX: "FOREX",
    CALC_FUTURES: "FUTURES",
    CALC_CFD: "CFD",
    CALC_CFDINDEX: "CFDINDEX",
    CALC_CFDLEVERAGE: "CFDLEVERAGE",
    CALC_FOREX_NO_LEVERAGE: "FOREX_NO_LEVERAGE",
}
# A symbol of these modes quotes one currency in another, so its price is a usable exchange rate.
RATE_MODES = (CALC_FOREX, CALC_FOREX_NO_LEVERAGE, CALC_CFD, CALC_CFDLEVERAGE)

SWAP_DISABLED = 0
SWAP_POINTS = 1
SWAP_BASE = 2
SWAP_MARGIN = 3
SWAP_ACCOUNT = 4
SWAP_INTEREST_CURRENT = 5
SWAP_INTEREST_OPEN = 6
INTEREST_YEAR_DAYS = Decimal("360")
SWAP_NAMES = {
    SWAP_DISABLED: "DISABLED",
    SWAP_POINTS: "POINTS",
    SWAP_BASE: "CURRENCY_BASE",
    SWAP_MARGIN: "CURRENCY_MARGIN",
    SWAP_ACCOUNT: "CURRENCY_DEPOSIT",
    SWAP_INTEREST_CURRENT: "INTEREST_CURRENT",
    SWAP_INTEREST_OPEN: "INTEREST_OPEN",
}

ZERO = Decimal("0")
ONE = Decimal("1")
TEN = Decimal("10")


class BrokerSymbolRefused(ValidationError):
    """The symbol cannot be backtested as stored (unsupported mode, incomplete settings)."""

    code = "BACKTEST_REFUSED"


def _mode_text(kind: str, value: int, names: dict[int, str]) -> str:
    known = ", ".join(f"{number} {name}" for number, name in names.items())
    return f"{kind} {value} is not supported by the backtest (supported: {known})"


def mode_refusal(calc_mode: int, swap_mode: int) -> str | None:
    """Why a symbol with these modes cannot be backtested, or None when both are supported."""
    if calc_mode not in CALC_NAMES:
        return _mode_text("calculation mode", calc_mode, CALC_NAMES)
    if swap_mode not in SWAP_NAMES:
        return _mode_text("swap mode", swap_mode, SWAP_NAMES)
    return None


@dataclass(frozen=True)
class BrokerTerms:
    """One symbol's stored settings, as the engine needs them."""

    name: str
    digits: int
    point: Decimal
    contract_size: Decimal
    tick_size: Decimal
    tick_value: Decimal
    volume_min: Decimal
    volume_max: Decimal
    volume_step: Decimal
    currency_base: str
    currency_profit: str
    currency_margin: str
    calc_mode: int
    swap_mode: int
    swap_long: Decimal
    swap_short: Decimal
    deposit_currency: str  # the connection's account currency: what `tick_value` is quoted in
    sessions: dict[str, Any]

    def __post_init__(self) -> None:
        if self.calc_mode not in CALC_NAMES:
            raise BrokerSymbolRefused(
                f"{self.name}: " + _mode_text("calculation mode", self.calc_mode, CALC_NAMES),
                details={"symbol": self.name, "calc_mode": self.calc_mode},
            )
        if self.swap_mode not in SWAP_NAMES:
            raise BrokerSymbolRefused(
                f"{self.name}: " + _mode_text("swap mode", self.swap_mode, SWAP_NAMES),
                details={"symbol": self.name, "swap_mode": self.swap_mode},
            )
        for field_name in ("point", "volume_step", "volume_min", "volume_max"):
            if getattr(self, field_name) <= 0:
                self._incomplete(field_name)
        if self.volume_max < self.volume_min:
            self._incomplete("volume_max")
        if self.calc_mode == CALC_FUTURES:
            for field_name in ("tick_size", "tick_value"):
                if getattr(self, field_name) <= 0:
                    self._incomplete(field_name)
        elif self.contract_size <= 0:
            self._incomplete("contract_size")
        if not self.currency_profit:
            self._incomplete("currency_profit")

    def _incomplete(self, field_name: str) -> None:
        raise BrokerSymbolRefused(
            f"{self.name}: the stored setting {field_name} is missing or zero; "
            "sync the symbols again from Forex > Markets",
            details={"symbol": self.name, "setting": field_name},
        )

    # ----------------------------------------------------------------- derived

    @property
    def pip_size(self) -> Decimal:
        """A pip is ten points on a 3- or 5-digit symbol, else one point. Used only to report
        pips and to read slippage and spread limits given in pips."""
        return self.point * TEN if self.digits in (3, 5) else self.point

    @property
    def calc_name(self) -> str:
        return CALC_NAMES[self.calc_mode]

    @property
    def swap_name(self) -> str:
        return SWAP_NAMES[self.swap_mode]

    @property
    def profit_in_deposit(self) -> bool:
        """FUTURES profit comes out of `tick_value`, which is in the deposit currency."""
        return self.calc_mode == CALC_FUTURES

    @property
    def profit_currency(self) -> str:
        return self.deposit_currency if self.profit_in_deposit else self.currency_profit

    # ----------------------------------------------------------------- money

    def profit(self, move: Decimal, lots: Decimal) -> tuple[Decimal, str]:
        """Profit of a price `move` (exit - entry for a long) on `lots`, and its currency."""
        if self.calc_mode == CALC_FUTURES:
            return move / self.tick_size * self.tick_value * lots, self.deposit_currency
        return move * self.contract_size * lots, self.currency_profit

    def notional(self, price: Decimal, lots: Decimal) -> tuple[Decimal, str]:
        """The value of the position at `price`, and its currency (margin and turnover)."""
        return self.profit(price, lots)

    def swap_credit(
        self,
        long: bool,
        lots: Decimal,
        *,
        price: Decimal = ZERO,
        entry_price: Decimal = ZERO,
    ) -> tuple[Decimal, str]:
        """One night's swap for `lots` (positive is a credit) and the currency it is in.
        `price` (now) and `entry_price` (open) are needed by the interest modes 5 and 6 only."""
        swap = self.swap_long if long else self.swap_short
        if self.swap_mode == SWAP_DISABLED:
            return ZERO, self.profit_currency
        if self.swap_mode in (SWAP_INTEREST_CURRENT, SWAP_INTEREST_OPEN):
            base_price = price if self.swap_mode == SWAP_INTEREST_CURRENT else entry_price
            if base_price <= 0:
                raise BrokerSymbolRefused(
                    f"{self.name}: swap mode {self.swap_mode} needs a price to work out the swap"
                )
            nightly = base_price * self.contract_size * lots * (swap / 100) / INTEREST_YEAR_DAYS
            return nightly, self.currency_profit
        if self.swap_mode == SWAP_POINTS:
            return swap * self.point * self.contract_size * lots, self.currency_profit
        if self.swap_mode == SWAP_BASE:
            return swap * lots, self.currency_base
        if self.swap_mode == SWAP_MARGIN:
            return swap * lots, self.currency_margin
        return swap * lots, self.deposit_currency

    def swap_currency(self) -> str | None:
        """The currency a nonzero swap is charged in, or None when no swap is charged."""
        if self.swap_mode == SWAP_DISABLED or (self.swap_long == 0 and self.swap_short == 0):
            return None
        return self.swap_credit(True, ONE, price=ONE, entry_price=ONE)[1]

    def round_lots(self, lots: Decimal) -> Decimal:
        """Down to the volume step, from the minimum, and no more than the maximum. Below the
        minimum is 0 lots: the caller refuses the entry."""
        if lots < self.volume_min:
            return ZERO
        room = min(lots, self.volume_max) - self.volume_min
        steps = (room / self.volume_step).to_integral_value(rounding=ROUND_DOWN)
        return self.volume_min + steps * self.volume_step

    def public(self) -> dict[str, Any]:
        """Every setting the run used, as text, for the report and the reproducibility hash."""
        return {
            "name": self.name,
            "digits": self.digits,
            "point": str(self.point),
            "contract_size": str(self.contract_size),
            "tick_size": str(self.tick_size),
            "tick_value": str(self.tick_value),
            "volume_min": str(self.volume_min),
            "volume_max": str(self.volume_max),
            "volume_step": str(self.volume_step),
            "currency_base": self.currency_base,
            "currency_profit": self.currency_profit,
            "currency_margin": self.currency_margin,
            "calc_mode": self.calc_mode,
            "calc_mode_name": self.calc_name,
            "swap_mode": self.swap_mode,
            "swap_mode_name": self.swap_name,
            "swap_long": str(self.swap_long),
            "swap_short": str(self.swap_short),
            "deposit_currency": self.deposit_currency,
            "pip_size": str(self.pip_size),
            "sessions": self.sessions,
        }


def terms_from_symbol(symbol: Any, deposit_currency: str) -> BrokerTerms:
    """Build the terms from a stored `Mt5Symbol` row (any object with the same fields)."""
    return BrokerTerms(
        name=symbol.name,
        digits=int(symbol.digits),
        point=Decimal(symbol.point),
        contract_size=Decimal(symbol.contract_size),
        tick_size=Decimal(symbol.tick_size),
        tick_value=Decimal(symbol.tick_value),
        volume_min=Decimal(symbol.volume_min),
        volume_max=Decimal(symbol.volume_max),
        volume_step=Decimal(symbol.volume_step),
        currency_base=str(symbol.currency_base).upper(),
        currency_profit=str(symbol.currency_profit).upper(),
        currency_margin=str(symbol.currency_margin).upper(),
        calc_mode=int(symbol.calc_mode),
        swap_mode=int(symbol.swap_mode),
        swap_long=Decimal(symbol.swap_long),
        swap_short=Decimal(symbol.swap_short),
        deposit_currency=deposit_currency.upper(),
        sessions=dict(symbol.sessions_json or {}),
    )
