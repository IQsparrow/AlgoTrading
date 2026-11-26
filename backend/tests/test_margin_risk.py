"""Margin check (D56). An explicit model is used so the test does not depend on placeholder
percents."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.backtest.simulator import SimConfig, simulate
from app.fno.costs import fno_cost_model
from app.fno.margin import MarginModel
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)
MODEL = MarginModel(
    model_id="in_fno_margin_v1",
    rates_as_of="2026-11-25",
    rates_status="RATES_TO_REVIEW",
    caveat="test model",
    default_pct=Decimal("0.10"),
    pct_by_underlying={"NIFTY": Decimal("0.10")},
)


def _dsl(qty: str = "50") -> StrategyDSL:
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "margin"},
            "context": {"timeframe": "15m"},
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}},
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}},
                ],
            },
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": qty},
                "stop_loss": {"method": "percent", "value": "5"},
            },
        }
    )


def _bars() -> list[Bar]:
    return [
        Bar(
            ts=DAY + STEP * i,
            open=Decimal("100"),
            high=Decimal("101"),
            low=Decimal("99"),
            close=Decimal("100"),
            volume=Decimal("1"),
        )
        for i in range(4)
    ]


def _cfg(capital: str) -> SimConfig:
    return SimConfig(
        initial_capital=Decimal(capital),
        slippage_bps=Decimal("0"),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        underlying="NIFTY",
        margin_model=MODEL,
        expiry_date=datetime(2026, 1, 29).date(),
    )


def test_entry_is_blocked_when_free_cash_is_below_margin():
    result = simulate(_dsl(), _bars(), _cfg("100"))
    assert result.trades == []
    assert any(s.reason.startswith("MARGIN") for s in result.skipped)


def test_entry_is_allowed_when_margin_fits_and_cash_is_not_the_full_notional():
    result = simulate(_dsl(), _bars(), _cfg("100000"))
    assert not any(s.reason.startswith("MARGIN") for s in result.skipped)
    # Fill is on bar 1 at 100, price unchanged. Margin is blocked, not lost: equity is capital
    # minus the entry costs only (D70), never capital minus notional or capital minus margin.
    buy_costs = fno_cost_model("FUT").leg("BUY", Decimal("5000")).total
    assert result.equity[1][1] == Decimal("100000") - buy_costs

