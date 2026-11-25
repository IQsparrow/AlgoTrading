"""Paper and backtest stay in parity on a short series (D45). The last bar is excluded, as in M6."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, simulate
from app.paper.engine import EngineState, Fill, advance
from app.paper.risk import RiskLimits
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)
STEP = timedelta(minutes=15)
ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}


def test_short_closed_trades_match_the_simulator():
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.1",
            "meta": {"name": "parity"},
            "context": {"timeframe": "15m"},
            "entry": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "short_entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "short_exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "10"},
                "stop_loss": {"method": "percent", "value": "8"},
            },
        }
    )
    day2 = datetime(2026, 1, 6, 3, 45, tzinfo=UTC)
    bars = []
    price = Decimal("100")
    for i in range(6):
        close = price - Decimal("1")
        bars.append(
            Bar(
                ts=DAY + STEP * i,
                open=price,
                high=price + Decimal("0.2"),
                low=close,
                close=close,
                volume=Decimal("1"),
            )
        )
        price = close
    bars.append(Bar(ts=day2, open=price, high=price, low=price, close=price, volume=Decimal("1")))
    cfg = SimConfig(
        initial_capital=Decimal("100000"),
        slippage_bps=Decimal("0"),
        lot_size=1,
        tick_size=Decimal("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
        segment="EQ",
        product="MIS",
    )
    sim = simulate(dsl, bars, cfg)
    state = EngineState()
    result = advance(
        dsl,
        bars,
        state,
        cfg,
        RiskLimits(False, 1000, Decimal("1000000"), 10, 0),
        Decimal("100000"),
        bars[0].ts,
    )
    expected = [t for t in sim.trades if t.exit_ts < bars[-1].ts]
    actual = [e.trade for e in result.events if isinstance(e, Fill) and e.trade is not None]
    assert expected
    assert actual == expected
