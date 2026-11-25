"""Indian equity intraday cost model (docs/07 Part A). Hand-computed expected values; every
charge is itemized."""

from __future__ import annotations

from decimal import Decimal

from app.backtest.costs import IN_EQUITY_INTRADAY_V1 as MODEL


def D(value: str) -> Decimal:
    return Decimal(value)


def test_sell_leg_is_itemized_to_the_paisa():
    leg = MODEL.leg("SELL", D("100000"))
    assert leg.brokerage == D("20.00")  # 0.03% = 30, capped at Rs 20
    assert leg.stt == D("25.00")  # 0.025% on sell turnover
    assert leg.exchange_txn == D("2.97")
    assert leg.sebi_fee == D("0.10")
    assert leg.stamp_duty == D("0.00")  # stamp duty is buy-side only
    assert leg.gst == D("4.15")  # 18% of (20 + 2.97 + 0.10) = 4.1526
    assert leg.total == D("52.22")


def test_buy_leg_has_stamp_duty_and_no_stt():
    leg = MODEL.leg("BUY", D("100000"))
    assert leg.stt == D("0.00")
    assert leg.stamp_duty == D("3.00")  # 0.003% on buy turnover
    assert leg.total == D("30.22")


def test_brokerage_is_capped_per_order():
    assert MODEL.leg("BUY", D("1000000")).brokerage == D("20.00")
    assert MODEL.leg("SELL", D("1000000")).brokerage == D("20.00")


def test_cost_breakdown_serialises_every_component_and_total():
    payload = MODEL.leg("BUY", D("100000")).to_json()
    assert set(payload) == {
        "brokerage",
        "stt",
        "exchange_txn",
        "sebi_fee",
        "stamp_duty",
        "gst",
        "total",
    }
    assert payload["total"] == "30.22"
    assert all(isinstance(v, str) for v in payload.values())


def test_model_identity_is_recorded():
    payload = MODEL.to_json()
    assert payload["model_id"] == "in_equity_intraday_v1"
    assert payload["brokerage_cap"] == "20"
