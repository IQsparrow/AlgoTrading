"""F&O cost model. Expected charges are computed from FNO_RATES, not remembered numbers."""

from __future__ import annotations

from decimal import Decimal

from app.core.money import money
from app.fno.costs import fno_cost_model
from app.fno.rates import FNO_RATES, RATES_STATUS, rate


def _expected(
    side: str, turnover: Decimal, segment: str, intrinsic: Decimal | None = None
) -> dict[str, Decimal]:
    model = fno_cost_model(segment)  # type: ignore[arg-type]
    brokerage = min(rate("brokerage_flat_inr"), rate("brokerage_cap_inr"))
    stt_key = "stt_fut_sell" if segment == "FUT" else "stt_opt_sell_premium"
    exchange_key = "exchange_fut" if segment == "FUT" else "exchange_opt"
    stamp_key = "stamp_buy_fut" if segment == "FUT" else "stamp_buy_opt"
    stt_base = turnover
    if intrinsic is not None:
        stt_base = intrinsic
        stt_key = "stt_opt_exercise_intrinsic"
    stt = (
        money(stt_base * rate(stt_key)) if side == "SELL" or intrinsic is not None else Decimal("0")
    )
    if intrinsic is not None and side == "BUY":
        stt = money(intrinsic * rate("stt_opt_exercise_intrinsic"))
    exchange = money(turnover * rate(exchange_key))
    sebi = money(turnover * rate("sebi"))
    stamp = (
        money(turnover * rate(stamp_key)) if side == "BUY" and intrinsic is None else Decimal("0")
    )
    gst = money((brokerage + exchange + sebi) * rate("gst"))
    return {
        "brokerage": brokerage,
        "stt": stt,
        "exchange": exchange,
        "stamp": stamp,
        "gst": gst,
        "model": model,
    }


def test_sell_charges_stt_and_buy_charges_stamp_from_config():
    turnover = Decimal("100000")
    fut = fno_cost_model("FUT")
    sell = fut.leg("SELL", turnover)
    buy = fut.leg("BUY", turnover)
    assert sell.stt == money(turnover * rate("stt_fut_sell"))
    assert buy.stt == Decimal("0")
    assert buy.stamp_duty == money(turnover * rate("stamp_buy_fut"))
    assert sell.stamp_duty == Decimal("0")
    assert buy.brokerage == min(rate("brokerage_flat_inr"), rate("brokerage_cap_inr"))


def test_futures_and_options_use_different_exchange_rates():
    turnover = Decimal("100000")
    fut = fno_cost_model("FUT").leg("BUY", turnover)
    opt = fno_cost_model("OPT").leg("BUY", turnover)
    assert fut.exchange_txn == money(turnover * rate("exchange_fut"))
    assert opt.exchange_txn == money(turnover * rate("exchange_opt"))
    assert fut.exchange_txn != opt.exchange_txn


def test_exercise_stt_uses_intrinsic_not_premium():
    premium = Decimal("5000")
    intrinsic = Decimal("20000")
    leg = fno_cost_model("OPT").leg("SELL", premium, intrinsic=intrinsic)
    assert leg.stt == money(intrinsic * rate("stt_opt_exercise_intrinsic"))
    assert leg.stt != money(premium * rate("stt_opt_sell_premium"))


def test_the_model_json_says_rates_are_unreviewed():
    payload = fno_cost_model("FUT").to_json()
    assert payload["rates_as_of"] == FNO_RATES["rates_as_of"]
    assert payload["rates_status"] == RATES_STATUS == "RATES_TO_REVIEW"
    assert payload["caveat"]
