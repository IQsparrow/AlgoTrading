"""Lot size history (D55). A later revision must not change a trade dated before it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, simulate
from app.fno.lots import LotRow, LotSizeError, lot_size_as_of
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)


def test_a_future_row_is_ignored_and_a_missing_history_fails_closed():
    rows = [
        LotRow(effective_from=datetime(2026, 6, 1).date(), lot_size=75, underlying_symbol="NIFTY")
    ]
    with pytest.raises(LotSizeError):
        lot_size_as_of(rows, datetime(2026, 1, 5).date(), underlying_symbol="NIFTY")


def test_an_instrument_row_beats_the_underlying_row():
    as_of = datetime(2026, 1, 5).date()
    rows = [
        LotRow(effective_from=as_of, lot_size=50, underlying_symbol="NIFTY"),
        LotRow(effective_from=as_of, lot_size=25, instrument_id="C1", underlying_symbol="NIFTY"),
    ]
    assert lot_size_as_of(rows, as_of, instrument_id="C1", underlying_symbol="NIFTY") == 25
    assert lot_size_as_of(rows, as_of, underlying_symbol="NIFTY") == 50


def test_a_later_lot_revision_does_not_change_a_run_that_ended_before_it():
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "lot"},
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
                "position_sizing": {"method": "fixed_qty", "value": "10"},
                "stop_loss": {"method": "percent", "value": "5"},
            },
        }
    )
    bars = [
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
    rows = [LotRow(effective_from=DAY.date(), lot_size=10, underlying_symbol="NIFTY")]

    def lot_on(day, instrument_id=""):
        return lot_size_as_of(rows, day, instrument_id=instrument_id, underlying_symbol="NIFTY")

    cfg = SimConfig(
        initial_capital=Decimal("100000"),
        slippage_bps=Decimal("0"),
        lot_size=1,
        tick_size=Decimal("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
        lot_on=lot_on,
    )
    first = simulate(dsl, bars, cfg)
    rows.append(
        LotRow(effective_from=datetime(2026, 6, 1).date(), lot_size=20, underlying_symbol="NIFTY")
    )
    second = simulate(dsl, bars, cfg)
    assert first.trades and first.trades[0].qty == 10
    assert [(t.qty, t.entry_price, t.exit_price) for t in first.trades] == [
        (t.qty, t.entry_price, t.exit_price) for t in second.trades
    ]
