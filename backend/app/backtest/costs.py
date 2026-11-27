"""Indian equity intraday (MIS) cost model, versioned (docs/07 Part A, D38).

Every charge is computed per order leg, rounded to paise, and itemized. The model id and every rate
are stored on each backtest run, so a rerun with the same model reproduces the same costs.

The rates are configuration. They approximate the NSE/SEBI/government schedule for intraday
equity and must be checked against the broker's and exchange's current published charges before
any result is relied on. Changing a rate means a new model id, never an in-place edit.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from app.core.money import money

Side = Literal["BUY", "SELL"]
ZERO = Decimal("0")


@dataclass(frozen=True)
class CostBreakdown:
    brokerage: Decimal
    stt: Decimal
    exchange_txn: Decimal
    sebi_fee: Decimal
    stamp_duty: Decimal
    gst: Decimal

    @property
    def total(self) -> Decimal:
        return (
            self.brokerage
            + self.stt
            + self.exchange_txn
            + self.sebi_fee
            + self.stamp_duty
            + self.gst
        )

    def to_json(self) -> dict[str, str]:
        return {
            "brokerage": str(self.brokerage),
            "stt": str(self.stt),
            "exchange_txn": str(self.exchange_txn),
            "sebi_fee": str(self.sebi_fee),
            "stamp_duty": str(self.stamp_duty),
            "gst": str(self.gst),
            "total": str(self.total),
        }


@dataclass(frozen=True)
class CostModel:
    model_id: str
    brokerage_rate: Decimal  # fraction of order turnover, per order
    brokerage_cap: Decimal  # INR per order
    stt_sell_rate: Decimal  # Securities Transaction Tax, sell side only (intraday)
    exchange_rate: Decimal  # exchange transaction charge, both sides
    sebi_rate: Decimal  # SEBI turnover fee, both sides
    stamp_buy_rate: Decimal  # stamp duty, buy side only (intraday)
    gst_rate: Decimal  # GST on brokerage + exchange + SEBI fee
    rate_set: str = ""  # which owner rate set was in force; "" = built-in rates (D97)

    def leg(self, side: Side, turnover: Decimal) -> CostBreakdown:
        brokerage = money(min(turnover * self.brokerage_rate, self.brokerage_cap))
        stt = money(turnover * self.stt_sell_rate) if side == "SELL" else money(ZERO)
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
            "brokerage_rate": str(self.brokerage_rate),
            "brokerage_cap": str(self.brokerage_cap),
            "stt_sell_rate": str(self.stt_sell_rate),
            "exchange_rate": str(self.exchange_rate),
            "sebi_rate": str(self.sebi_rate),
            "stamp_buy_rate": str(self.stamp_buy_rate),
            "gst_rate": str(self.gst_rate),
        }


IN_EQUITY_INTRADAY_V1 = CostModel(
    model_id="in_equity_intraday_v1",
    brokerage_rate=Decimal("0.0003"),  # 0.03% of turnover
    brokerage_cap=Decimal("20"),  # Rs 20 per order
    stt_sell_rate=Decimal("0.00025"),  # 0.025% on sell turnover
    exchange_rate=Decimal("0.0000297"),  # 0.00297% NSE transaction charge
    sebi_rate=Decimal("0.000001"),  # Rs 10 per crore
    stamp_buy_rate=Decimal("0.00003"),  # 0.003% on buy turnover
    gst_rate=Decimal("0.18"),  # 18%
)

DEFAULT_COST_MODEL = IN_EQUITY_INTRADAY_V1


def equity_cost_model(model_id: str) -> CostModel | None:
    """The equity model with the rates in force now (D97), or None for an unknown id."""
    if model_id != IN_EQUITY_INTRADAY_V1.model_id:
        return None
    from app.fno.rates import FNO_RATES, rate_set_tag

    table = FNO_RATES["equity_intraday"]
    assert isinstance(table, dict)
    return CostModel(
        model_id=model_id,
        brokerage_rate=Decimal(str(table["brokerage_rate"])),
        brokerage_cap=Decimal(str(table["brokerage_cap"])),
        stt_sell_rate=Decimal(str(table["stt_sell_rate"])),
        exchange_rate=Decimal(str(table["exchange_rate"])),
        sebi_rate=Decimal(str(table["sebi_rate"])),
        stamp_buy_rate=Decimal(str(table["stamp_buy_rate"])),
        gst_rate=Decimal(str(table["gst_rate"])),
        rate_set=rate_set_tag(),
    )
