"""The Forex cost model (docs/17 §3.5): spread first, then optional commission and swap.

There is no exchange charge, tax or stamp duty. A buy fills at the ask and a sell at the bid, so
the spread is paid inside the fill prices; it is still reported as its own line so a backtest
can show what the spread cost. Values are simulation defaults, not a broker's price list.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.core.errors import ValidationError
from app.core.money import money
from app.fx.math import BUY, SELL, PairTerms, Rates, convert, units
from app.fx.sessions import rollovers_between

MODEL_ID = "fx_sim_v1"
ZERO = Decimal("0")
TRIPLE_SWAP_WEEKDAY = 2  # Wednesday's rollover carries the weekend: three nights


@dataclass(frozen=True)
class FxCostModel:
    """`spread_pips` set: every fill uses that spread. Left None: the bar's stored spread is
    used, and the pair's typical spread when the bar has none."""

    model_id: str = MODEL_ID
    spread_pips: Decimal | None = None
    slippage_pips: Decimal = ZERO  # added against the trader on every fill
    commission_per_lot: Decimal = ZERO  # per side, per standard lot
    commission_currency: str = "USD"
    swap_long_pips: Decimal = ZERO  # per night; negative is a charge, positive a credit
    swap_short_pips: Decimal = ZERO
    max_spread_pips: Decimal | None = None  # a fill is refused above this (abnormal spread)
    notes: str = field(default="simulation defaults; set the values for your own account")

    def __post_init__(self) -> None:
        for name in ("slippage_pips", "commission_per_lot"):
            if getattr(self, name) < 0:
                raise ValidationError(f"{name} cannot be negative")
        for name in ("spread_pips", "max_spread_pips"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise ValidationError(f"{name} cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            key: (None if value is None else str(value)) if key != "notes" else value
            for key, value in asdict(self).items()
        }

    def version_hash(self) -> str:
        """Changes when any value that affects a result changes (not the notes)."""
        body = {k: v for k, v in self.to_dict().items() if k != "notes"}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FxCostModel:
        known = {
            "spread_pips",
            "slippage_pips",
            "commission_per_lot",
            "swap_long_pips",
            "swap_short_pips",
            "max_spread_pips",
        }
        unknown = sorted(set(data) - known - {"commission_currency", "notes", "model_id"})
        if unknown:
            raise ValidationError("unknown cost model fields", details={"fields": unknown})
        values: dict[str, Any] = {}
        for key in known & set(data):
            raw = data[key]
            if raw is None:
                values[key] = None
                continue
            if isinstance(raw, float):
                raise ValidationError(f"{key} must be a string or whole number, not a float")
            try:
                values[key] = Decimal(str(raw))
            except ArithmeticError:
                raise ValidationError(f"{key} is not a number") from None
            if not values[key].is_finite():
                raise ValidationError(f"{key} is not a number")
        for key in ("slippage_pips", "commission_per_lot", "swap_long_pips", "swap_short_pips"):
            if key in values and values[key] is None:
                raise ValidationError(f"{key} cannot be empty")
        if "commission_currency" in data:
            currency = str(data["commission_currency"]).strip().upper()
            if len(currency) != 3 or not currency.isalpha():
                raise ValidationError("commission_currency must be a 3-letter code")
            values["commission_currency"] = currency
        if "notes" in data:
            values["notes"] = str(data["notes"])[:200]
        return cls(**values)


DEFAULT_MODEL = FxCostModel()


def spread_for(
    model: FxCostModel, terms: PairTerms, bar_spread: Decimal | None, typical_pips: Decimal
) -> Decimal:
    """The spread a fill uses, in price units."""
    if model.spread_pips is not None:
        return model.spread_pips * terms.pip_size
    if bar_spread is not None and bar_spread >= 0:
        return bar_spread
    return typical_pips * terms.pip_size


def spread_refusal(model: FxCostModel, terms: PairTerms, spread: Decimal) -> str | None:
    """Reason a fill is refused for an abnormal spread, or None."""
    if model.max_spread_pips is None:
        return None
    in_pips = spread / terms.pip_size
    if in_pips > model.max_spread_pips:
        return f"spread {in_pips.normalize():f} pips is above the limit of " + (
            f"{model.max_spread_pips.normalize():f} pips"
        )
    return None


def fill_price(
    model: FxCostModel, terms: PairTerms, side: str, mid: Decimal, spread: Decimal
) -> Decimal:
    """Buy at the ask, sell at the bid, then slippage against the trader."""
    if side not in (BUY, SELL):
        raise ValidationError("side must be BUY or SELL")
    half = spread / 2
    slip = model.slippage_pips * terms.pip_size
    return mid + half + slip if side == BUY else mid - half - slip


@dataclass(frozen=True)
class FxCosts:
    """All in the account currency. `spread` and `slippage` are already inside the fill prices;
    `commission` and `swap` are charged on top. `swap` is negative for a credit."""

    spread: Decimal
    slippage: Decimal
    commission: Decimal
    swap: Decimal
    nights: int

    @property
    def charged(self) -> Decimal:
        """What is taken from cash beyond the fill prices."""
        return self.commission + self.swap

    @property
    def total(self) -> Decimal:
        return self.spread + self.slippage + self.commission + self.swap

    def to_dict(self) -> dict[str, Any]:
        return {
            "spread": str(self.spread),
            "slippage": str(self.slippage),
            "commission": str(self.commission),
            "swap": str(self.swap),
            "nights": self.nights,
            "charged": str(self.charged),
            "total": str(self.total),
        }


def swap_nights(entry_ts: datetime, exit_ts: datetime) -> int:
    """Nights charged between two times: one per 17:00 New York rollover held through, and
    three for Wednesday's."""
    nights = 0
    for day in rollovers_between(entry_ts, exit_ts):
        nights += 3 if day.weekday() == TRIPLE_SWAP_WEEKDAY else 1
    return nights


def round_trip_costs(
    model: FxCostModel,
    terms: PairTerms,
    *,
    side: str,
    lots: Decimal,
    entry_spread: Decimal,
    exit_spread: Decimal,
    entry_ts: datetime,
    exit_ts: datetime,
    account_ccy: str,
    rates: Rates,
) -> FxCosts:
    """Itemised cost of one closed trade. `side` is the entry side."""
    size = units(terms, lots)

    def to_account(amount_quote: Decimal) -> Decimal:
        return money(convert(amount_quote, terms.quote, account_ccy, rates))

    spread = to_account((entry_spread + exit_spread) / 2 * size)
    slippage = to_account(model.slippage_pips * terms.pip_size * size * 2)
    commission = money(
        convert(model.commission_per_lot * lots * 2, model.commission_currency, account_ccy, rates)
    )
    nights = swap_nights(entry_ts, exit_ts)
    per_night_pips = model.swap_long_pips if side == BUY else model.swap_short_pips
    # A negative swap in pips is a charge, so the cost is its opposite.
    swap = to_account(-per_night_pips * terms.pip_size * size * nights)
    return FxCosts(
        spread=spread, slippage=slippage, commission=commission, swap=swap, nights=nights
    )
