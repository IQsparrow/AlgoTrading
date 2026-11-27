"""Indian F&O cost model `in_fno_v1` (docs/07, docs/19, D56).

Same `CostBreakdown` shape as the equity model. Every rate is read from `app.fno.rates`. Nothing
in this file is a remembered exchange rate. `rates_status` is `RATES_TO_REVIEW` until the schedule
is checked.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from app.backtest.costs import CostBreakdown, Side
from app.core.money import money
from app.fno.rates import FNO_RATES, rate, rate_set_tag

ZERO = Decimal("0")
Segment = Literal["FUT", "OPT"]


@dataclass(frozen=True)
class FnOCostModel:
    model_id: str
    segment: Segment
    rates_as_of: str
    rates_status: str
    caveat: str
    brokerage_flat: Decimal
    brokerage_cap: Decimal
    stt_sell_rate: Decimal
    stt_exercise_rate: Decimal
    exchange_rate: Decimal
    sebi_rate: Decimal
    stamp_buy_rate: Decimal
    gst_rate: Decimal
    rate_set: str = ""  # which owner rate set was in force; "" = built-in placeholders (D97)

    def leg(
        self, side: Side, turnover: Decimal, *, intrinsic: Decimal | None = None
    ) -> CostBreakdown:
        """Charges for one order leg.

        `turnover` is contract value for futures and premium for options. `intrinsic` is set only
        when an in-the-money option is exercised; STT is then on intrinsic value instead of
        premium.
        """
        brokerage = money(min(self.brokerage_flat, self.brokerage_cap))
        if side == "SELL" and intrinsic is not None and self.segment == "OPT":
            stt = money(intrinsic * self.stt_exercise_rate)
        elif side == "SELL":
            stt = money(turnover * self.stt_sell_rate)
        else:
            stt = money(ZERO)
        exchange = money(turnover * self.exchange_rate)
        sebi = money(turnover * self.sebi_rate)
        stamp = money(turnover * self.stamp_buy_rate) if side == "BUY" else money(ZERO)
        gst = money((brokerage + exchange + sebi) * self.gst_rate)
        return CostBreakdown(
            brokerage=brokerage,
            stt=stt,
            exchange_txn=exchange,
            sebi_fee=sebi,
            stamp_duty=stamp,
            gst=gst,
        )

    def to_json(self) -> dict[str, str]:
        tag = {"rate_set": self.rate_set} if self.rate_set else {}
        return {
            **tag,
            "model_id": self.model_id,
            "segment": self.segment,
            "rates_as_of": self.rates_as_of,
            "rates_status": self.rates_status,
            "caveat": self.caveat,
            "brokerage_flat": str(self.brokerage_flat),
            "brokerage_cap": str(self.brokerage_cap),
            "stt_sell_rate": str(self.stt_sell_rate),
            "stt_exercise_rate": str(self.stt_exercise_rate),
            "exchange_rate": str(self.exchange_rate),
            "sebi_rate": str(self.sebi_rate),
            "stamp_buy_rate": str(self.stamp_buy_rate),
            "gst_rate": str(self.gst_rate),
        }


def fno_cost_model(segment: Segment) -> FnOCostModel:
    exchange_key = "exchange_fut" if segment == "FUT" else "exchange_opt"
    stamp_key = "stamp_buy_fut" if segment == "FUT" else "stamp_buy_opt"
    stt_key = "stt_fut_sell" if segment == "FUT" else "stt_opt_sell_premium"
    return FnOCostModel(
        model_id="in_fno_v1",
        segment=segment,
        rates_as_of=str(FNO_RATES["rates_as_of"]),
        rates_status=str(FNO_RATES["status"]),
        caveat=str(FNO_RATES["caveat"]),
        brokerage_flat=rate("brokerage_flat_inr"),
        brokerage_cap=rate("brokerage_cap_inr"),
        stt_sell_rate=rate(stt_key),
        stt_exercise_rate=rate("stt_opt_exercise_intrinsic"),
        exchange_rate=rate(exchange_key),
        sebi_rate=rate("sebi"),
        stamp_buy_rate=rate(stamp_key),
        gst_rate=rate("gst"),
        rate_set=rate_set_tag(),
    )


IN_FNO_V1_FUT = fno_cost_model("FUT")
IN_FNO_V1_OPT = fno_cost_model("OPT")
