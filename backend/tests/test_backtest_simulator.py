"""Backtest replay and engine invariants (docs/07 Part A, docs/10 mandatory tests).

Covers: next-bar-open fills, stop/target fills (including gaps and same-bar ties), MIS square-off,
itemized costs and cash reconciliation, sizing and lot rounding, warm-up cutoff, daily loss limit,
trailing-stop refusal, prefix-consistent indicators (no look-ahead), Decimal-only money,
and metrics.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.metrics import compute_metrics
from app.backtest.simulator import SimConfig, SimulationError, simulate
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, evaluate, prepare

DAY1 = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)  # 09:15 IST
DAY2 = datetime(2026, 1, 6, 3, 45, tzinfo=UTC)  # 09:15 IST, next day
STEP = timedelta(minutes=15)

ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
SQUARE_OFF = "MIS square-off at session end"


def D(value) -> Decimal:
    return Decimal(str(value))


def bar(ts: datetime, o, h, lo, c, v=1000) -> Bar:
    return Bar(ts=ts, open=D(o), high=D(h), low=D(lo), close=D(c), volume=D(v))


def ohlc(start: datetime, rows) -> list[Bar]:
    return [bar(start + STEP * k, *row) for k, row in enumerate(rows)]


def make_dsl(
    *,
    entry=ALWAYS,
    exit=NEVER,
    stop=("percent", "2"),
    target=None,
    sizing=("fixed_qty", "10"),
    max_daily_loss=None,
    trailing=None,
    indicators=None,
) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": sizing[0], "value": sizing[1]},
        "stop_loss": {"method": stop[0], "value": stop[1]},
    }
    if target is not None:
        risk["target"] = {"method": target[0], "value": target[1]}
    if trailing is not None:
        risk["trailing_stop"] = {"enabled": True, "method": trailing[0], "value": trailing[1]}
    if max_daily_loss is not None:
        risk["max_daily_loss"] = max_daily_loss
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "test"},
            "context": {"timeframe": "15m"},
            "indicators": indicators or [],
            "entry": {"type": "group", "op": "AND", "conditions": [entry]},
            "exit": {"type": "group", "op": "AND", "conditions": [exit]},
            "risk": risk,
        }
    )


def config(capital="100000", lot=1) -> SimConfig:
    return SimConfig(
        initial_capital=D(capital),
        slippage_bps=D("0"),
        lot_size=lot,
        tick_size=D("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
    )


# Bar 0 decides, bar 1 fills at its open at 101; stop at 99.00 (101 * 0.98, rounded up to the tick).
FOUR_BAR_DAY = [
    (100, 101, 99, 100),
    (101, 102, 100, 101),
    (102, 103, 101, 102),
    (103, 104, 102, 103),
]


def test_order_decided_on_a_bar_fills_at_the_next_open_and_squares_off_at_session_close():
    bars = ohlc(DAY1, FOUR_BAR_DAY)
    result = simulate(make_dsl(), bars, config())
    assert len(result.trades) == 1
    t = result.trades[0]
    assert t.entry_ts == bars[1].ts
    assert t.entry_price == D("101")
    assert t.exit_ts == bars[3].ts
    assert t.exit_price == D("103")
    assert t.exit_reason == SQUARE_OFF
    assert t.qty == 10


def test_stop_fills_at_the_stop_level_on_an_intrabar_touch():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (100, 100, 98, 99), (99, 99, 99, 99)]
    bars = ohlc(DAY1, rows)
    result = simulate(make_dsl(), bars, config())
    t = result.trades[0]
    assert t.exit_reason == "stop loss hit"
    assert t.exit_ts == bars[2].ts
    assert t.exit_price == D("99")  # open 100 is above the stop, so the stop level fills


def test_stop_gap_below_the_level_fills_at_the_open():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (97, 98, 96, 97), (97, 97, 97, 97)]
    result = simulate(make_dsl(), ohlc(DAY1, rows), config())
    t = result.trades[0]
    assert t.exit_reason == "stop loss hit (gap through)"
    assert t.exit_price == D("97")  # gapped through the stop, so the open is the fill


def test_target_fills_at_the_target_level():
    # Target = 101 + 2% = 103.02, rounded up to the tick = 103.05.
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (101, 104, 100, 103), (103, 103, 103, 103)]
    result = simulate(make_dsl(target=("percent", "2")), ohlc(DAY1, rows), config())
    t = result.trades[0]
    assert t.exit_reason == "target hit"
    assert t.exit_price == D("103.05")


def test_stop_wins_when_stop_and_target_are_touched_on_the_same_bar():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (101, 104, 98, 101), (101, 101, 101, 101)]
    result = simulate(make_dsl(target=("percent", "2")), ohlc(DAY1, rows), config())
    t = result.trades[0]
    assert t.exit_reason == "stop loss hit"
    assert t.exit_price == D("99")


def test_positions_never_carry_overnight_mis_square_off_each_session():
    day1 = [(100, 100, 100, 100), (101, 101, 101, 101), (102, 102, 102, 102)]
    day2 = [(110, 110, 110, 110), (111, 111, 111, 111), (112, 112, 112, 112)]
    bars = ohlc(DAY1, day1) + ohlc(DAY2, day2)
    result = simulate(make_dsl(stop=("percent", "50")), bars, config())
    assert len(result.trades) == 2
    assert result.trades[0].exit_ts == bars[2].ts
    assert result.trades[0].exit_reason == SQUARE_OFF
    assert result.trades[1].entry_ts == bars[4].ts
    assert result.trades[1].exit_ts == bars[5].ts
    assert result.trades[1].exit_reason == SQUARE_OFF


def test_exposure_counts_every_bar_held_including_the_session_square_off_bar():
    bars = ohlc(DAY1, FOUR_BAR_DAY)
    result = simulate(make_dsl(), bars, config())
    assert len(result.equity) == 4
    assert result.bars_in_position == 3  # held through bars 1, 2 and 3 (square-off at bar 3 close)


def test_position_opened_and_squared_off_on_the_same_bar_counts_as_exposed():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (101, 101, 101, 101)])
    result = simulate(make_dsl(), bars, config())
    assert len(result.trades) == 1
    assert result.trades[0].entry_ts == bars[1].ts
    assert result.trades[0].exit_ts == bars[1].ts
    assert result.bars_in_position == 1


def test_costs_are_itemized_per_leg_and_cash_reconciles_to_final_equity():
    bars = ohlc(DAY1, FOUR_BAR_DAY)
    cfg = config()
    result = simulate(make_dsl(), bars, cfg)
    t = result.trades[0]
    assert t.gross_pnl == D("20")  # 10 * (103 - 101)
    assert t.buy_costs == IN_EQUITY_INTRADAY_V1.leg("BUY", D("1010"))
    assert t.sell_costs == IN_EQUITY_INTRADAY_V1.leg("SELL", D("1030"))
    assert t.costs == t.buy_costs.total + t.sell_costs.total
    assert t.net_pnl == t.gross_pnl - t.costs
    # Flat at the end, so equity equals initial capital plus the net P&L of every trade.
    assert result.final_equity == cfg.initial_capital + t.net_pnl


def test_percent_capital_sizing_is_rounded_down_to_the_lot_size():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (102, 102, 102, 102), (103, 103, 103, 103)]
    # 10% of 100000 at 101 is 99 shares; with a lot of 30 that rounds down to 90.
    result = simulate(make_dsl(sizing=("percent_capital", "10")), ohlc(DAY1, rows), config(lot=30))
    assert result.trades[0].qty == 90


def test_size_below_one_lot_is_skipped_with_a_reason_not_traded():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (102, 102, 102, 102), (103, 103, 103, 103)]
    result = simulate(make_dsl(sizing=("percent_capital", "0.01")), ohlc(DAY1, rows), config())
    assert result.trades == []
    assert any("size below one lot" in s.reason for s in result.skipped)


def test_warm_up_bars_before_start_ts_do_not_fill_or_record_equity():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (102, 102, 102, 102), (103, 103, 103, 103)]
    bars = ohlc(DAY1, rows)
    result = simulate(make_dsl(), bars, config(), start_ts=bars[2].ts)
    assert result.trades[0].entry_ts == bars[2].ts
    assert result.trades[0].entry_price == D("102")
    assert [ts for ts, _ in result.equity] == [bars[2].ts, bars[3].ts]


def test_max_daily_loss_blocks_new_entries_for_the_rest_of_that_day_only():
    cfg = config(capital="1000000")
    day1 = [
        (100, 100, 100, 100),  # decide
        (101, 101, 101, 101),  # fill at 101, stop at 100.00
        (100, 100, 99, 100),  # stop hit: loss of about 1000
        (100, 100, 100, 100),  # blocked: loss limit reached
        (100, 100, 100, 100),
        (100, 100, 100, 100),  # last bar of day 1
    ]
    day2 = [(100, 100, 100, 100), (100, 100, 100, 100), (100, 100, 100, 100)]
    bars = ohlc(DAY1, day1) + ohlc(DAY2, day2)
    result = simulate(
        make_dsl(stop=("percent", "1"), sizing=("fixed_qty", "1000"), max_daily_loss="100"),
        bars,
        cfg,
    )
    assert result.trades[0].exit_reason == "stop loss hit"
    blocked = [s for s in result.skipped if "max daily loss" in s.reason]
    assert len(blocked) == 1
    assert len(result.trades) == 2  # entries resume on the next IST day


def test_trailing_stop_is_applied_not_ignored():
    """Full behaviour is in test_trailing_time_exit.py; here: enabling it no longer refuses."""
    result = simulate(make_dsl(trailing=("percent", "1")), ohlc(DAY1, FOUR_BAR_DAY), config())
    assert len(result.trades) == 1


def test_empty_bars_and_out_of_range_start_are_refused():
    with pytest.raises(SimulationError):
        simulate(make_dsl(), [], config())
    bars = ohlc(DAY1, FOUR_BAR_DAY)
    with pytest.raises(SimulationError):
        simulate(make_dsl(), bars, config(), start_ts=bars[-1].ts + timedelta(days=30))


def _wave_bars(count: int) -> list[Bar]:
    bars: list[Bar] = []
    prev = D(100)
    for k in range(count):
        close = D(100 + ((k * 37) % 13) - 6)
        high = max(prev, close) + 1
        low = min(prev, close) - 1
        bars.append(bar(DAY1 + STEP * k, prev, high, low, close))
        prev = close
    return bars


CROSS_DSL_INDICATORS = [
    {"id": "ema_fast", "type": "EMA", "params": {"period": 3}},
    {"id": "ema_slow", "type": "EMA", "params": {"period": 5}},
]


def test_indicators_are_prefix_consistent_so_replay_cannot_see_the_future():
    bars = _wave_bars(40)
    dsl = make_dsl(
        entry={"type": "crossover", "left": "ema_fast", "right": "ema_slow", "direction": "above"},
        exit={"type": "crossover", "left": "ema_fast", "right": "ema_slow", "direction": "below"},
        indicators=CROSS_DSL_INDICATORS,
    )
    full_values = prepare(dsl, bars)
    for k in range(3, len(bars)):
        partial = prepare(dsl, bars[:k])
        for ind_id in ("ema_fast", "ema_slow"):
            assert partial[ind_id]["value"] == full_values[ind_id]["value"][:k]


def test_signals_on_a_prefix_match_the_full_series_signals_up_to_that_bar():
    bars = _wave_bars(40)
    dsl = make_dsl(
        entry={"type": "crossover", "left": "ema_fast", "right": "ema_slow", "direction": "above"},
        exit={"type": "crossover", "left": "ema_fast", "right": "ema_slow", "direction": "below"},
        indicators=CROSS_DSL_INDICATORS,
    )
    full = evaluate(dsl, bars)
    assert full, "the wave series should produce crossover signals"
    for k in range(5, len(bars)):
        assert evaluate(dsl, bars[:k]) == [s for s in full if s.index < k]


def test_all_money_and_price_values_are_decimal_never_float():
    result = simulate(make_dsl(), ohlc(DAY1, FOUR_BAR_DAY), config())
    t = result.trades[0]
    for value in (
        t.entry_price,
        t.exit_price,
        t.entry_value,
        t.exit_value,
        t.gross_pnl,
        t.costs,
        t.net_pnl,
        t.mae,
        t.mfe,
        result.turnover,
        result.final_equity,
    ):
        assert isinstance(value, Decimal)
    assert all(isinstance(v, Decimal) for _, v in result.equity)


def test_metrics_with_no_trades_are_defined_without_division_errors():
    result = simulate(
        make_dsl(
            entry={"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
        ),
        ohlc(DAY1, FOUR_BAR_DAY),
        config(),
    )
    metrics = compute_metrics(result, D("100000"), 900)
    assert metrics["number_of_trades"] == 0
    assert metrics["win_rate"] is None
    assert metrics["profit_factor"] is None
    assert not any(isinstance(v, float) for v in metrics.values())
