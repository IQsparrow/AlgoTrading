"""Market IV from the real premium (D82). The label is `market`, never `assumed`."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.options.pricer import year_fraction
from app.options.pricing import implied_vol

IV_SOURCE_MARKET = "market"


def market_iv(
    premium: Decimal,
    spot: Decimal,
    strike: Decimal,
    expiry: date,
    at: datetime,
    right: Any,
    rate: Decimal,
    dividend: Decimal,
) -> Decimal | None:
    """Implied vol of a real premium. None when the premium is outside the model or the solver
    cannot find a root; never a substitute volatility."""
    return implied_vol(
        premium, spot, strike, year_fraction(at, expiry), rate, dividend, right
    )
