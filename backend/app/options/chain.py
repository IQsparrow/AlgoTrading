"""Synthetic option chain. Premiums come from the underlying close at `as_of`, not a second
random walk.

The close is an argument. Callers must not pass a price from a bar after `as_of`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.money import price
from app.fno.rates import (
    RATES_AS_OF,
    RATES_CAVEAT,
    RATES_STATUS,
    dividend_yield,
    placeholder_iv,
    rate,
    risk_free_rate,
    strike_step,
)
from app.options.pricing import Greeks, bs_price, greeks
from app.options.selection import atm_strike, format_strike, option_symbol


def _year_fraction(as_of: date, expiry: date, year_basis: Decimal) -> Decimal:
    days = (expiry - as_of).days
    if days <= 0:
        return Decimal(0)
    return Decimal(days) / year_basis


@dataclass(frozen=True)
class ChainRow:
    symbol: str
    right: str
    strike: Decimal
    premium: Decimal
    iv: Decimal
    greeks: Greeks
    time_years: Decimal

    def to_json(self) -> dict[str, str]:
        return {
            "symbol": self.symbol,
            "right": self.right,
            "strike": format_strike(self.strike),
            "premium": str(self.premium),
            "iv": str(self.iv),
            "delta": str(self.greeks.delta),
            "gamma": str(self.greeks.gamma),
            "theta": str(self.greeks.theta),
            "vega": str(self.greeks.vega),
            "rho": str(self.greeks.rho),
            "time_years": str(self.time_years),
        }


def chain_strikes(spot: Decimal, step: Decimal, wings: int) -> list[Decimal]:
    if wings < 0:
        raise ValueError("chain wings cannot be negative")
    center = atm_strike(spot, step)
    out: list[Decimal] = []
    for offset in range(-wings, wings + 1):
        strike = center + step * Decimal(offset)
        if strike > 0:
            out.append(strike)
    return out


def build_chain(
    underlying: str,
    expiry: date,
    as_of: date,
    spot: Decimal,
    *,
    wings: int | None = None,
) -> list[ChainRow]:
    """CE and PE at each strike. Premium and Greeks use only `spot`, `as_of`, and config rates."""
    if as_of > expiry:
        return []
    step = strike_step(underlying)
    width = wings if wings is not None else int(str(rate("chain_wings")))
    year_basis = rate("year_basis")
    t = _year_fraction(as_of, expiry, year_basis)
    r = risk_free_rate()
    dividend = dividend_yield(underlying)
    vol = placeholder_iv(underlying)
    rows: list[ChainRow] = []
    for strike in chain_strikes(spot, step, width):
        for right in ("CE", "PE"):
            premium = bs_price(spot, strike, t, r, dividend, vol, right)  # type: ignore[arg-type]
            rows.append(
                ChainRow(
                    symbol=option_symbol(underlying, expiry, right, strike),
                    right=right,
                    strike=strike,
                    premium=premium,
                    iv=vol,
                    greeks=greeks(  # type: ignore[arg-type]
                        spot, strike, t, r, dividend, vol, right, year_basis=year_basis
                    ),
                    time_years=price(t) if t != 0 else Decimal(0),
                )
            )
    return rows


def chain_meta() -> dict[str, str]:
    return {
        "rates_as_of": RATES_AS_OF.isoformat(),
        "rates_status": RATES_STATUS,
        "caveat": RATES_CAVEAT,
        "iv_source": "assumed",
    }
