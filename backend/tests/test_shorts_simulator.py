"""ENTER_SHORT / EXIT_SHORT. v1.0 stays long-only. Delivery equity shorts are rejected."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, simulate
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, evaluate
from app.strategies.validator import shorts_rejected

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)
ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}


def _short_dsl(*, target: bool = False) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": "fixed_qty", "value": "10"},
        "stop_loss": {"method": "percent", "value": "2"},
    }
    if target:
        risk["target"] = {"method": "rr", "value": "1"}
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.1",
            "meta": {"name": "short"},
            "context": {"timeframe": "15m"},
            "entry": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "short_entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "short_exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": risk,
        }
    )


def _cfg(**extra) -> SimConfig:
    base = dict(
        initial_capital=Decimal("100000"),
        slippage_bps=Decimal("0"),
        lot_size=1,
        tick_size=Decimal("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
        segment="EQ",
        product="MIS",
    )
    base.update(extra)
    return SimConfig(**base)


def _bars(rows) -> list[Bar]:
    return [
        Bar(
            ts=DAY + STEP * i,
            open=Decimal(str(o)),
            high=Decimal(str(h)),
            low=Decimal(str(lo)),
            close=Decimal(str(c)),
            volume=Decimal("1"),
        )
        for i, (o, h, lo, c) in enumerate(rows)
    ]


def test_v1_cannot_carry_a_short_group_and_stays_long_only():
    with pytest.raises(ValidationError):
        StrategyDSL.model_validate(
            {
                "dsl_schema_version": "1.0",
                "meta": {"name": "no"},
                "context": {"timeframe": "15m"},
                "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
                "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
                "short_entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
                "short_exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
                "risk": {
                    "position_sizing": {"method": "fixed_qty", "value": "1"},
                    "stop_loss": {"method": "percent", "value": "2"},
                },
            }
        )
    long = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "long"},
            "context": {"timeframe": "15m"},
            "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "1"},
                "stop_loss": {"method": "percent", "value": "2"},
            },
        }
    )
    bars = _bars([(100, 101, 99, 100), (100, 101, 99, 100)])
    assert all(s.type != "ENTER_SHORT" for s in evaluate(long, bars))


def test_a_short_profits_when_price_falls_and_the_stop_is_above_entry():
    bars = _bars([(100, 101, 99, 100), (100, 101, 99, 100), (90, 91, 89, 90), (90, 91, 89, 90)])
    result = simulate(_short_dsl(), bars, _cfg())
    assert result.trades
    trade = result.trades[0]
    assert trade.side == "SHORT"
    assert trade.gross_pnl > 0
    assert trade.exit_reason == "MIS square-off at session end"


def test_stop_wins_when_a_short_bar_touches_stop_and_target():
    bars = _bars(
        [(100, 101, 99, 100), (100, 101, 99, 100), (100, 110, 90, 100), (100, 101, 99, 100)]
    )
    result = simulate(_short_dsl(target=True), bars, _cfg())
    assert result.trades[0].exit_reason == "stop loss hit"


def test_delivery_equity_shorts_are_rejected_and_mis_equity_is_not():
    dsl = _short_dsl()
    assert shorts_rejected(dsl, "EQ", "CNC")
    assert shorts_rejected(dsl, "IDX", "MIS")
    assert shorts_rejected(dsl, "EQ", "MIS") is None
    assert shorts_rejected(dsl, "FUT", "NRML") is None
