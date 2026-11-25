"""`in_fno_margin_v1`: notional times a configurable percent (D56).

This is a SPAN-plus-exposure proxy, not a SPAN file. The percent comes from config and is an
approximation.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.core.money import money
from app.fno.rates import FNO_RATES, RATES_CAVEAT, RATES_STATUS, margin_pct

ZERO = Decimal("0")


@dataclass(frozen=True)
class MarginModel:
    model_id: str
    rates_as_of: str
    rates_status: str
    caveat: str
    default_pct: Decimal
    pct_by_underlying: dict[str, Decimal]

    def required(self, notional: Decimal, underlying: str = "") -> Decimal:
        pct = self.pct_by_underlying.get(underlying, self.default_pct)
        if pct < 0:
            raise ValueError("margin percent cannot be negative")
        return money(abs(notional) * pct)

    def option_required(
        self,
        premium_notional: Decimal,
        underlying_notional: Decimal | None,
        side: str,
        underlying: str = "",
    ) -> Decimal:
        """Long options: premium only. Short options: premium plus percent of underlying notional.

        This is not a SPAN file. The premium is reserved, not credited on top of this amount.
        """
        premium = money(abs(premium_notional))
        if side != "SHORT":
            return premium
        if underlying_notional is None:
            raise ValueError("short option margin needs the underlying notional")
        return money(
            premium
            + abs(underlying_notional) * self.pct_by_underlying.get(underlying, self.default_pct)
        )

    def to_json(self) -> dict[str, str]:
        return {
            "model_id": self.model_id,
            "rates_as_of": self.rates_as_of,
            "rates_status": self.rates_status,
            "caveat": self.caveat,
            "default_pct": str(self.default_pct),
        }


def margin_model_from_config() -> MarginModel:
    table = FNO_RATES["margin_pct"]
    if not isinstance(table, dict):
        raise TypeError("margin_pct config must be a map")
    return MarginModel(
        model_id="in_fno_margin_v1",
        rates_as_of=str(FNO_RATES["rates_as_of"]),
        rates_status=str(FNO_RATES["status"]),
        caveat=str(FNO_RATES["caveat"]),
        default_pct=Decimal(str(table["DEFAULT"])),
        pct_by_underlying={k: Decimal(str(v)) for k, v in table.items() if k != "DEFAULT"},
    )


def placeholder_margin(notional: Decimal, underlying: str) -> Decimal:
    """Margin from the placeholder schedule. Prefer an explicit MarginModel in tests."""
    return money(abs(notional) * margin_pct(underlying))


def order_margin(
    model: MarginModel,
    notional: Decimal,
    underlying: str,
    *,
    segment: str = "EQ",
    side: str = "LONG",
    underlying_notional: Decimal | None = None,
) -> Decimal:
    """Futures and equity keep `required`. Options use the premium rule."""
    if segment != "OPT":
        return model.required(notional, underlying)
    return model.option_required(notional, underlying_notional, side, underlying)


assert RATES_STATUS == "RATES_TO_REVIEW"
assert RATES_CAVEAT
