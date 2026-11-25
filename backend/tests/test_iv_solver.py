"""IV solver. A round trip uses the price the pricer just produced, not a remembered vol."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.fno.rates import dividend_yield, placeholder_iv, risk_free_rate
from app.options.chain import build_chain
from app.options.pricing import bs_price, implied_vol

SPOT = Decimal("100")
STRIKE = Decimal("100")
YEAR = Decimal("1")
RATE = Decimal("0.05")
DIV = Decimal("0")
VOL = Decimal("0.20")


def test_round_trip_recovers_vol():
    premium = bs_price(SPOT, STRIKE, YEAR, RATE, DIV, VOL, "CE")
    solved = implied_vol(premium, SPOT, STRIKE, YEAR, RATE, DIV, "CE")
    assert solved is not None
    assert abs(solved - VOL) <= Decimal("0.0001")


def test_put_round_trip():
    premium = bs_price(
        Decimal("90"), Decimal("100"), Decimal("0.5"), RATE, DIV, Decimal("0.25"), "PE"
    )
    solved = implied_vol(premium, Decimal("90"), Decimal("100"), Decimal("0.5"), RATE, DIV, "PE")
    assert solved is not None
    assert abs(solved - Decimal("0.25")) <= Decimal("0.0001")


def test_no_convergence_or_impossible_price_is_none():
    assert implied_vol(Decimal("1000"), SPOT, STRIKE, YEAR, RATE, DIV, "CE") is None
    assert implied_vol(Decimal("0"), SPOT, STRIKE, YEAR, RATE, DIV, "CE") is None
    assert implied_vol(Decimal("10"), SPOT, STRIKE, Decimal(0), RATE, DIV, "CE") is None


def test_deep_otm_still_solves_when_the_price_is_inside_the_model():
    premium = bs_price(Decimal("50"), Decimal("100"), YEAR, RATE, DIV, Decimal("0.8"), "CE")
    solved = implied_vol(premium, Decimal("50"), Decimal("100"), YEAR, RATE, DIV, "CE")
    assert solved is not None
    assert abs(solved - Decimal("0.8")) <= Decimal("0.0001")


def test_chain_premiums_round_trip_to_the_assumed_iv():
    """The chain prices with the assumed placeholder vol; inverting its premium must return it."""
    spot = Decimal("24000")
    vol = placeholder_iv("NIFTY")
    rows = build_chain("NIFTY", date(2026, 1, 29), date(2026, 1, 5), spot, wings=0)
    assert len(rows) == 2
    for row in rows:
        solved = implied_vol(
            row.premium,
            spot,
            row.strike,
            row.time_years,
            risk_free_rate(),
            dividend_yield("NIFTY"),
            row.right,
        )
        assert solved is not None, row
        assert abs(solved - vol) <= Decimal("0.0005"), (row.right, solved)
