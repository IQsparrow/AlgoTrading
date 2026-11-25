"""Rollover closes the old contract and opens the new one. Both legs are costed. Exit wins if
both fire."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.backtest.simulator import SimConfig, simulate
from app.core.time import to_ist
from app.fno.continuous import RawQuote, build_continuous, to_sim_inputs
from app.fno.costs import fno_cost_model
from app.fno.expiry import trading_days_before
from app.fno.margin import MarginModel
from app.fno.synthetic import ContractSpec, contract_symbol
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

UTC = UTC


def _session(day, n=4) -> list[datetime]:
    start = datetime(day.year, day.month, day.day, 3, 45, tzinfo=UTC)
    return [start + timedelta(minutes=15 * i) for i in range(n)]


def test_rollover_writes_two_costed_legs_at_the_raw_opens():
    expiry = datetime(2026, 1, 15, tzinfo=UTC).date()
    roll = trading_days_before(expiry, 2)
    nxt = expiry + timedelta(days=7)
    old = ContractSpec(contract_symbol("NIFTY", expiry, "weekly"), "NIFTY", expiry, "weekly", 50)
    new = ContractSpec(contract_symbol("NIFTY", nxt, "weekly"), "NIFTY", nxt, "weekly", 50)
    before = roll - timedelta(days=1)
    while before.weekday() >= 5:
        before -= timedelta(days=1)
    stamps = _session(before) + _session(roll)
    old_bars = [
        Bar(
            ts=ts,
            open=Decimal("100"),
            high=Decimal("101"),
            low=Decimal("99"),
            close=Decimal("100"),
            volume=Decimal("1"),
        )
        for ts in stamps
    ]
    new_bars = [
        Bar(
            ts=ts,
            open=Decimal("110"),
            high=Decimal("111"),
            low=Decimal("109"),
            close=Decimal("110"),
            volume=Decimal("1"),
        )
        for ts in stamps
    ]
    series = build_continuous([old, new], {old.symbol: old_bars, new.symbol: new_bars})
    bars, quotes = to_sim_inputs(series)
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "roll"},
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
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "20"},
            },
        }
    )
    result = simulate(
        dsl,
        bars,
        SimConfig(
            initial_capital=Decimal("100000"),
            slippage_bps=Decimal("0"),
            lot_size=50,
            tick_size=Decimal("0.05"),
            cost_model=fno_cost_model("FUT"),
            segment="FUT",
            product="NRML",
            underlying="NIFTY",
            margin_model=MarginModel(
                "m", "2026-11-25", "RATES_TO_REVIEW", "t", Decimal("0.10"), {}
            ),
            quotes=quotes,
            lots_override=1,
        ),
    )
    rolled = [t for t in result.trades if t.exit_reason == "ROLLOVER"]
    assert len(rolled) == 1
    assert rolled[0].exit_price == Decimal("100")
    assert rolled[0].costs > 0
    assert rolled[0].instrument_id == old.symbol
    roll_ts = next(ts for ts, q in quotes.items() if isinstance(q, RawQuote) and q.roll_from_id)
    assert to_ist(rolled[0].exit_ts).date() == to_ist(roll_ts).date()
