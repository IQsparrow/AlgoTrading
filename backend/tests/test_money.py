"""Invariant: Decimal-only money (no float leakage). (docs/10 §3)"""

from decimal import Decimal

import pytest

from app.core.money import money, price, to_decimal


def test_to_decimal_rejects_float():
    with pytest.raises(TypeError):
        to_decimal(1.23)  # type: ignore[arg-type]


def test_money_quantizes_2dp():
    assert money("10.005") == Decimal("10.01")  # half-up
    assert money("10") == Decimal("10.00")


def test_price_quantizes_6dp():
    assert price("1.2345678") == Decimal("1.234568")


def test_decimal_passthrough():
    assert to_decimal(Decimal("5")) == Decimal("5")
    assert to_decimal("5") == Decimal("5")
    assert to_decimal(5) == Decimal("5")
