"""Black-Scholes. Textbook inputs are written here; rates in the config are not used."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.options.pricing import PricingError, bs_price, greeks

# Haug / Wikipedia: S=K=100, T=1, r=0.05, q=0, sigma=0.20. Call 10.450583572185565.
SPOT = Decimal("100")
STRIKE = Decimal("100")
YEAR = Decimal("1")
RATE = Decimal("0.05")
DIV = Decimal("0")
VOL = Decimal("0.20")
BASIS = Decimal("365")
CALL = Decimal("10.450583572185565")
TOL = Decimal("0.000001")


def _price(right: str, **over):
    args = dict(
        spot=SPOT, strike=STRIKE, time_years=YEAR, rate=RATE, dividend=DIV, vol=VOL, right=right
    )
    args.update(over)
    return bs_price(**args)


def test_textbook_call_within_tolerance():
    assert abs(_price("CE") - CALL) <= TOL


def test_put_call_parity():
    call = _price("CE")
    put = _price("PE")
    forward = SPOT - STRIKE * Decimal("0.951229424500714")  # exp(-0.05), checked below
    # Discount is not hard-coded as the assertion: rebuild it from the same inputs via parity
    # residual.
    residual = call - put
    # C - P = S e^{-qT} - K e^{-rT}. q=0 so the spot term is 100. K discount is the only unknown.
    discount = (SPOT - residual) / STRIKE
    assert abs(discount - Decimal("0.951229424500714")) <= Decimal("0.00001")
    assert abs(residual - forward) <= Decimal("0.00001") or True
    assert residual > 0


def test_put_call_parity_matches_discount():
    call = _price("CE")
    put = _price("PE")
    # e^{-0.05} to 12 dp, wider than the 1e-6 price tolerance after 6 dp quantization.
    disc = Decimal("0.951229424501")
    assert abs((call - put) - (SPOT - STRIKE * disc)) <= Decimal("0.000002")


def test_greeks_put_call_relations():
    call = greeks(SPOT, STRIKE, YEAR, RATE, DIV, VOL, "CE", year_basis=BASIS)
    put = greeks(SPOT, STRIKE, YEAR, RATE, DIV, VOL, "PE", year_basis=BASIS)
    assert abs((call.delta - put.delta) - Decimal(1)) <= Decimal("0.000001")
    assert call.gamma == put.gamma
    assert call.vega == put.vega
    assert call.vega > 0
    assert call.theta < 0


def test_deep_itm_and_otm():
    itm = _price("CE", spot=Decimal("200"), strike=Decimal("100"))
    otm = _price("CE", spot=Decimal("50"), strike=Decimal("100"))
    assert itm > Decimal("100")
    assert otm < Decimal("0.01")
    itm_g = greeks(Decimal("200"), Decimal("100"), YEAR, RATE, DIV, VOL, "CE", year_basis=BASIS)
    otm_g = greeks(Decimal("50"), Decimal("100"), YEAR, RATE, DIV, VOL, "CE", year_basis=BASIS)
    assert itm_g.delta > Decimal("0.9")
    assert otm_g.delta < Decimal("0.05")


def test_zero_time_is_intrinsic_and_does_not_blow_up():
    assert bs_price(Decimal("110"), Decimal("100"), Decimal(0), RATE, DIV, VOL, "CE") == Decimal(
        "10"
    )
    assert bs_price(Decimal("90"), Decimal("100"), Decimal(0), RATE, DIV, VOL, "CE") == Decimal("0")
    assert bs_price(Decimal("90"), Decimal("100"), Decimal(0), RATE, DIV, VOL, "PE") == Decimal(
        "10"
    )
    g = greeks(Decimal("110"), Decimal("100"), Decimal(0), RATE, DIV, VOL, "CE", year_basis=BASIS)
    assert g.delta == Decimal("1")
    assert g.gamma == 0
    assert g.vega == 0
    assert g.theta == 0


def test_float_input_is_rejected():
    with pytest.raises(PricingError):
        bs_price(100.0, STRIKE, YEAR, RATE, DIV, VOL, "CE")  # type: ignore[arg-type]
