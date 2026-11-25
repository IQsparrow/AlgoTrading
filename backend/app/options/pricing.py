"""Black-Scholes, Greeks, and implied vol. The only module allowed to use float (D52).

Inputs and outputs are Decimal. Float is used only for the closed form and the solver, then
converted back at the boundary. Rates are arguments: this module does not read the rate config.

Theta is per calendar day (year theta / year_basis). Vega is per 1 volatility point (0.01).
Rho is per 1 percentage point of the rate (0.01). Gamma is per 1 point of the underlying.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from app.core.money import price

Right = Literal["CE", "PE"]
_VOL_LO = 1e-6
_VOL_HI = 5.0
_PRICE_TOL = 1e-8
_GREEK_QUANT = Decimal("0.00000001")


class PricingError(ValueError):
    """Inputs that have no Black-Scholes price. Not a solver miss."""


@dataclass(frozen=True)
class Greeks:
    delta: Decimal
    gamma: Decimal
    theta: Decimal
    vega: Decimal
    rho: Decimal


def _f(value: Decimal) -> float:
    if isinstance(value, float):  # pragma: no cover - guard
        raise PricingError("float is not allowed at the pricing boundary; pass Decimal")
    return float(value)


def _finite(value: float, label: str) -> float:
    if not math.isfinite(value):
        raise PricingError(f"{label} is not finite")
    return value


def _dec(value: float) -> Decimal:
    return Decimal(str(_finite(value, "value")))


def _greek(value: float) -> Decimal:
    return _dec(value).quantize(_GREEK_QUANT)


def _ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _npdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def _check(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    dividend: float,
    vol: float,
    right: str,
) -> None:
    if right not in ("CE", "PE"):
        raise PricingError("right must be CE or PE")
    if spot <= 0 or strike <= 0:
        raise PricingError("spot and strike must be positive")
    if time_years < 0 or rate < 0 or dividend < 0 or vol < 0:
        raise PricingError("time, rate, dividend, and vol cannot be negative")


def _intrinsic(spot: float, strike: float, right: str) -> float:
    if right == "CE":
        return max(spot - strike, 0.0)
    return max(strike - spot, 0.0)


def _d1_d2(
    spot: float, strike: float, time_years: float, rate: float, dividend: float, vol: float
) -> tuple[float, float]:
    sqrt_t = math.sqrt(time_years)
    d1 = (math.log(spot / strike) + (rate - dividend + 0.5 * vol * vol) * time_years) / (
        vol * sqrt_t
    )
    return d1, d1 - vol * sqrt_t


def _price_f(
    spot: float,
    strike: float,
    time_years: float,
    rate: float,
    dividend: float,
    vol: float,
    right: str,
) -> float:
    if time_years == 0 or vol == 0:
        # Zero vol is the discounted forward intrinsic, not a limit of the density.
        forward = spot * math.exp((rate - dividend) * time_years)
        disc_k = strike * math.exp(-rate * time_years)
        if right == "CE":
            return math.exp(-dividend * time_years) * spot - disc_k if forward > strike else 0.0
        return disc_k - math.exp(-dividend * time_years) * spot if forward < strike else 0.0
    d1, d2 = _d1_d2(spot, strike, time_years, rate, dividend, vol)
    disc_s = math.exp(-dividend * time_years)
    disc_k = math.exp(-rate * time_years)
    if right == "CE":
        return spot * disc_s * _ncdf(d1) - strike * disc_k * _ncdf(d2)
    return strike * disc_k * _ncdf(-d2) - spot * disc_s * _ncdf(-d1)


def bs_price(
    spot: Decimal,
    strike: Decimal,
    time_years: Decimal,
    rate: Decimal,
    dividend: Decimal,
    vol: Decimal,
    right: Right,
) -> Decimal:
    """European price. At zero time to expiry this is the intrinsic value, not a limit."""
    s, k, t, r, q, v = (_f(spot), _f(strike), _f(time_years), _f(rate), _f(dividend), _f(vol))
    _check(s, k, t, r, q, v, right)
    if t == 0:
        return price(Decimal(str(_intrinsic(s, k, right))))
    return price(Decimal(str(_finite(_price_f(s, k, t, r, q, v, right), "price"))))


def greeks(
    spot: Decimal,
    strike: Decimal,
    time_years: Decimal,
    rate: Decimal,
    dividend: Decimal,
    vol: Decimal,
    right: Right,
    *,
    year_basis: Decimal,
) -> Greeks:
    """Greeks. At zero time, delta is 1/-1/0 (0.5 at exact ATM) and the other Greeks are 0."""
    s, k, t, r, q, v = (_f(spot), _f(strike), _f(time_years), _f(rate), _f(dividend), _f(vol))
    basis = _f(year_basis)
    _check(s, k, t, r, q, v, right)
    if basis <= 0:
        raise PricingError("year_basis must be positive")
    if t == 0 or v == 0:
        intrinsic = _intrinsic(s, k, right)
        if s == k:
            delta = 0.5 if right == "CE" else -0.5
        elif intrinsic > 0:
            delta = 1.0 if right == "CE" else -1.0
        else:
            delta = 0.0
        return Greeks(
            delta=_greek(delta),
            gamma=_greek(0.0),
            theta=_greek(0.0),
            vega=_greek(0.0),
            rho=_greek(0.0),
        )
    d1, d2 = _d1_d2(s, k, t, r, q, v)
    disc_s = math.exp(-q * t)
    disc_k = math.exp(-r * t)
    pdf = _npdf(d1)
    sqrt_t = math.sqrt(t)
    gamma = disc_s * pdf / (s * v * sqrt_t)
    vega_per_point = s * disc_s * pdf * sqrt_t / 100.0
    if right == "CE":
        delta = disc_s * _ncdf(d1)
        theta_year = (
            -s * disc_s * pdf * v / (2.0 * sqrt_t)
            - r * k * disc_k * _ncdf(d2)
            + q * s * disc_s * _ncdf(d1)
        )
        rho_per_point = k * t * disc_k * _ncdf(d2) / 100.0
    else:
        delta = disc_s * (_ncdf(d1) - 1.0)
        theta_year = (
            -s * disc_s * pdf * v / (2.0 * sqrt_t)
            + r * k * disc_k * _ncdf(-d2)
            - q * s * disc_s * _ncdf(-d1)
        )
        rho_per_point = -k * t * disc_k * _ncdf(-d2) / 100.0
    return Greeks(
        delta=_greek(delta),
        gamma=_greek(gamma),
        theta=_greek(theta_year / basis),
        vega=_greek(vega_per_point),
        rho=_greek(rho_per_point),
    )


def implied_vol(
    price_value: Decimal,
    spot: Decimal,
    strike: Decimal,
    time_years: Decimal,
    rate: Decimal,
    dividend: Decimal,
    right: Right,
) -> Decimal | None:
    """Newton, then bisection on [1e-6, 5]. None when the price is outside the model or the solver
    misses."""
    target = _f(price_value)
    s, k, t, r, q = (_f(spot), _f(strike), _f(time_years), _f(rate), _f(dividend))
    _check(s, k, t, r, q, _VOL_LO, right)
    if t == 0 or not math.isfinite(target) or target < 0:
        return None
    low_price = _price_f(s, k, t, r, q, _VOL_LO, right)
    high_price = _price_f(s, k, t, r, q, _VOL_HI, right)
    if target < low_price - _PRICE_TOL or target > high_price + _PRICE_TOL:
        return None

    def raw_vega(vol: float) -> float:
        d1, _ = _d1_d2(s, k, t, r, q, vol)
        return s * math.exp(-q * t) * _npdf(d1) * math.sqrt(t)

    vol = 0.2
    for _ in range(50):
        model = _price_f(s, k, t, r, q, vol, right)
        diff = model - target
        if abs(diff) < _PRICE_TOL:
            return _greek(vol)
        vega = raw_vega(vol)
        if vega < 1e-8:
            break
        nxt = vol - diff / vega
        if nxt <= _VOL_LO or nxt >= _VOL_HI:
            break
        vol = nxt
    lo, hi = _VOL_LO, _VOL_HI
    mid = vol
    for _ in range(80):
        mid = (lo + hi) / 2.0
        model = _price_f(s, k, t, r, q, mid, right)
        if abs(model - target) < _PRICE_TOL:
            return _greek(mid)
        if model < target:
            lo = mid
        else:
            hi = mid
    if abs(_price_f(s, k, t, r, q, mid, right) - target) < 1e-6:
        return _greek(mid)
    return None
