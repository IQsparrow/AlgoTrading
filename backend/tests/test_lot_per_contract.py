"""Lot size belongs to the traded contract (D69). A roll keeps the number of lots and takes the new
contract's lot size."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.simulator import SimConfig, plan_entry, rolled_quantity, simulate
from app.fno.continuous import RawQuote
from app.fno.costs import fno_cost_model
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = datetime(2026, 11, 17, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)
EXPIRY = date(2027, 1, 28)
LOTS = {"NEAR": 50, "FAR": 75}


def _lot_on(day: date, instrument_id: str) -> int:
    return LOTS[instrument_id]


def _cfg(lots_override: int | None = None, lot_on=_lot_on, quotes=None) -> SimConfig:
    return SimConfig(
        initial_capital=Decimal("1000000"),
        slippage_bps=Decimal("0"),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        underlying="NIFTY",
        expiry_date=EXPIRY,
        lot_on=lot_on,
        lots_override=lots_override,
        quotes=quotes,
    )


def _dsl() -> StrategyDSL:
    always = {"type": "group", "op": "AND", "conditions": [
        {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}]}
    exit_on_rise = {"type": "group", "op": "AND", "conditions": [
        {"type": "compare", "left": "close", "op": ">", "right": {"const": "101.5"}}]}
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.1",
            "meta": {"name": "lots"},
            "context": {"timeframe": "15m"},
            "entry": always,
            "exit": exit_on_rise,
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "50"},
            },
        }
    )


def test_sizing_uses_the_lot_of_the_traded_contract():
    dsl = _dsl()
    cfg = _cfg(lots_override=2)
    day = DAY.date()
    near = plan_entry(dsl, {}, None, 0, Decimal("100"), Decimal("1000000"), cfg,
                      side="LONG", trade_date=day, instrument_id="NEAR")[0]
    far = plan_entry(dsl, {}, None, 0, Decimal("100"), Decimal("1000000"), cfg,
                     side="LONG", trade_date=day, instrument_id="FAR")[0]
    assert near is not None and near.qty == 100
    assert far is not None and far.qty == 150


def test_a_roll_keeps_the_number_of_lots_and_takes_the_new_lot():
    cfg = _cfg()
    day = DAY.date()
    assert rolled_quantity(cfg, 100, day, "NEAR", "FAR") == 150
    with pytest.raises(ValueError, match="LOT_SIZE"):
        rolled_quantity(cfg, 90, day, "NEAR", "FAR")


def test_without_a_lot_history_a_roll_keeps_the_quantity():
    cfg = _cfg(lot_on=None)
    assert rolled_quantity(cfg, 100, DAY.date(), "NEAR", "FAR") == 100


def test_a_simulated_roll_closes_the_old_lots_and_reopens_the_same_lot_count():
    closes = [100, 100, 100, 100, 100, 101, 102, 103]
    bars: list[Bar] = []
    previous = Decimal(closes[0])
    for i, value in enumerate(closes):
        close = Decimal(value)
        opened = previous
        bars.append(
            Bar(
                ts=DAY + STEP * i,
                open=opened,
                high=max(opened, close),
                low=min(opened, close),
                close=close,
                volume=Decimal("1"),
            )
        )
        previous = close
    quotes: dict[datetime, RawQuote] = {}
    for i, bar in enumerate(bars):
        far_leg = i >= 4
        quotes[bar.ts] = RawQuote(
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            contract_id="FAR" if far_leg else "NEAR",
            expiry=EXPIRY,
            roll_from_id="NEAR" if i == 4 else None,
            roll_from_open=bar.open if i == 4 else None,
            roll_to_open=bar.open if i == 4 else None,
            instrument_id="FAR" if far_leg else "NEAR",
        )
    cfg = _cfg(lots_override=2, quotes=quotes)

    result = simulate(_dsl(), bars, cfg)

    assert [t.instrument_id for t in result.trades] == ["NEAR", "FAR"]
    assert [t.qty for t in result.trades] == [100, 150]
    assert [t.exit_reason for t in result.trades] == ["ROLLOVER", "exit rules satisfied"]
    assert not any(s.reason.startswith("LOT_SIZE") for s in result.skipped)
