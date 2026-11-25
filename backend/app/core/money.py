"""Decimal money helpers (Decision D8). NEVER use float for money."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, getcontext
from typing import Union

getcontext().prec = 28

Number = Union[int, str, Decimal]

MONEY_QUANT = Decimal("0.01")  # 2 dp for currency
PRICE_QUANT = Decimal("0.000001")  # 6 dp for prices/pips


def to_decimal(value: Number) -> Decimal:
    """Convert int/str/Decimal to Decimal. Floats are rejected to avoid precision bugs."""
    if isinstance(value, float):  # pragma: no cover - guard
        raise TypeError("float is not allowed for money; pass str/int/Decimal")
    return value if isinstance(value, Decimal) else Decimal(str(value))


def money(value: Number) -> Decimal:
    return to_decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def price(value: Number) -> Decimal:
    return to_decimal(value).quantize(PRICE_QUANT, rounding=ROUND_HALF_UP)
