"""Partial exits in the Indian backtest (D111, docs/28 section 2).

Simulator-level tests on hand-made bars: step levels, rounding down to lots, a skipped step, the
stop moved to entry, stop before step on one bar, every exit reason for the remainder, exact
reconciliation with cash, no look-ahead, and reproducibility.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1, CostBreakdown
from app.backtest.partial_exits import split_costs
from app.backtest.simulator import SimConfig, SimResult, SimulationError, simulate
from app.fno.costs import fno_cost_model
from app.fno.margin import margin_model_from_config
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY1 = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)  # 09:15 IST
STEP = timedelta(minutes=15)
ONCE = {"type": "compare", "left": "close", "op": "<", "right": {"const": "100.1"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
BELOW_100_3 = {"type": "compare", "left": "close", "op": "<", "right": {"const": "100.3"}}
ITEMS = ("brokerage", "stt", "exchange_txn", "sebi_fee", "stamp_duty", "gst")


def D(value) -> Decimal:
    return Decimal(str(value))


def bars_of(rows, start: datetime = DAY1) -> list[Bar]:
    return [
        Bar(ts=start + STEP * k, open=D(o), high=D(h), low=D(lo), close=D(c), volume=D(1000))
        for k, (o, h, lo, c) in enumerate(rows)
    ]


def make_dsl(
    steps,
    *,
    move_stop=False,
    stop=("percent", "2"),
    target=("rr", "3"),
    qty="100",
    exit=NEVER,
    trailing=None,
    exit_time=None,
    short=False,
    indicators=None,
) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": "fixed_qty", "value": qty},
        "stop_loss": {"method": stop[0], "value": stop[1]},
        "partial_exits": {
            "steps": [{"method": m, "value": v, "close_percent": p} for m, v, p in steps],
            "move_stop_to_entry": move_stop,
        },
    }
    if target is not None:
        risk["target"] = {"method": target[0], "value": target[1]}
    if trailing is not None:
        risk["trailing_stop"] = {"enabled": True, "method": trailing[0], "value": trailing[1]}
    context: dict = {"timeframe": "15m"}
    if exit_time is not None:
        context["exit_time"] = exit_time
    doc = {
        "dsl_schema_version": "1.5",
        "meta": {"name": "partial"},
        "context": context,
        "indicators": indicators or [],
        "entry": {"type": "group", "op": "AND", "conditions": [NEVER if short else ONCE]},
        "exit": {"type": "group", "op": "AND", "conditions": [exit]},
        "risk": risk,
    }
    if short:
        doc["short_entry"] = {"type": "group", "op": "AND", "conditions": [ONCE]}
        doc["short_exit"] = {"type": "group", "op": "AND", "conditions": [NEVER]}
    return StrategyDSL.model_validate(doc)


def equity_cfg(lot: int = 1, capital="1000000") -> SimConfig:
    return SimConfig(
        initial_capital=D(capital),
        slippage_bps=D("0"),
        lot_size=lot,
        tick_size=D("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
    )


def futures_cfg(expiry: date | None = date(2026, 1, 29)) -> SimConfig:
    return SimConfig(
        initial_capital=D("5000000"),
        slippage_bps=D("0"),
        lot_size=50,
        tick_size=D("0.05"),
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        underlying="NIFTY",
        expiry_date=expiry,
        margin_model=margin_model_from_config(),
    )


def rows_of(result: SimResult) -> list[tuple[int, str, str]]:
    return [(t.qty, format(t.exit_price.normalize(), "f"), t.exit_reason) for t in result.trades]


def assert_reconciles(result: SimResult, cfg: SimConfig) -> None:
    """Flat at the end: the cash change is exactly the sum of the rows' net results."""
    net = sum((t.net_pnl for t in result.trades), Decimal(0))
    assert result.final_equity == cfg.initial_capital + net


# The worked example of docs/28 section 2.4. Bar 0 decides, bar 1 fills 100 shares at 100.
# Stop 98 (2 %), so 1R = 2: step 1 at 102 (50 %), step 2 at 104 (25 %), target at 106.
EXAMPLE = [
    (100, 100, 100, 100),
    (100, 101, 99.5, 100.5),
    (101, 102.5, 100.5, 102),  # step 1 fills at 102; the stop moves to 100
    (102, 104.2, 101, 104),  # step 2 fills at 104
    (104, 104.5, 99.8, 100.2),  # the stop at entry (100) is hit
    (100.2, 100.3, 100.15, 100.2),
]
TWO_STEPS = [("rr", "1", "50"), ("rr", "2", "25")]


def test_the_worked_example_of_the_design_document():
    cfg = equity_cfg()
    result = simulate(make_dsl(TWO_STEPS, move_stop=True), bars_of(EXAMPLE), cfg)
    assert rows_of(result) == [
        (50, "102", "partial exit 1"),
        (25, "104", "partial exit 2"),
        (25, "100", "stop at entry hit"),
    ]
    assert [t.gross_pnl for t in result.trades] == [D(100), D(100), D(0)]
    assert {t.position for t in result.trades} == {1}
    assert all(
        t.entry_price == D(100) and t.entry_ts == bars_of(EXAMPLE)[1].ts for t in result.trades
    )
    assert_reconciles(result, cfg)


def test_entry_costs_are_shared_out_exactly_and_each_fill_pays_its_own_exit_costs():
    result = simulate(make_dsl(TWO_STEPS, move_stop=True), bars_of(EXAMPLE), equity_cfg())
    charged = IN_EQUITY_INTRADAY_V1.leg("BUY", D(100) * 100)
    for item in ITEMS:
        assert sum(getattr(t.buy_costs, item) for t in result.trades) == getattr(charged, item)
    first, second, last = result.trades
    assert first.sell_costs == IN_EQUITY_INTRADAY_V1.leg("SELL", D(50) * 102)
    assert second.sell_costs == IN_EQUITY_INTRADAY_V1.leg("SELL", D(25) * 104)
    assert last.sell_costs == IN_EQUITY_INTRADAY_V1.leg("SELL", D(25) * 100)


def test_split_costs_never_loses_or_invents_a_paisa():
    costs = CostBreakdown(D("0.01"), D("0.05"), D("3.33"), D("0.02"), D("1"), D("0.61"))
    part, rest = split_costs(costs, 1, 3)
    for item in ITEMS:
        assert getattr(part, item) + getattr(rest, item) == getattr(costs, item)
        assert getattr(part, item) >= 0 and getattr(rest, item) >= 0
    assert part.brokerage == D("0") and rest.brokerage == D("0.01")  # rounded down


def test_step_quantities_round_down_to_whole_lots_and_a_zero_lot_step_is_skipped_and_listed():
    # 90 shares in lots of 30: 50 % is 45 -> 30; 25 % is 22.5 -> 0 lots, skipped.
    cfg = equity_cfg(lot=30)
    result = simulate(make_dsl(TWO_STEPS, qty="90"), bars_of(EXAMPLE), cfg)
    assert [t.qty for t in result.trades] == [30, 60]
    assert result.trades[0].exit_reason == "partial exit 1"
    skipped = [s for s in result.skipped if s.reason.startswith("PARTIAL_EXIT")]
    assert len(skipped) == 1
    assert skipped[0].ts == bars_of(EXAMPLE)[1].ts  # recorded at the entry
    assert (
        "position 1: step 2 (25%) skipped: it rounds down to zero lots of 30" in skipped[0].reason
    )
    assert_reconciles(result, cfg)


def test_without_move_stop_to_entry_the_stop_stays_where_it_was():
    result = simulate(make_dsl(TWO_STEPS), bars_of(EXAMPLE), equity_cfg())
    # Bar 4's low of 99.8 is above the original stop of 98; the day ends with a square-off.
    assert rows_of(result)[-1] == (25, "100.2", "MIS square-off at session end")


def test_the_stop_wins_when_one_bar_touches_both_the_stop_and_a_step():
    rows = [
        (100, 100, 100, 100),
        (100, 101, 99.5, 100.5),
        (100.5, 102.5, 97.5, 101),  # touches 102 (step 1) and 98 (stop)
        (101, 101, 101, 101),
    ]
    cfg = equity_cfg()
    result = simulate(make_dsl(TWO_STEPS), bars_of(rows), cfg)
    assert rows_of(result) == [(100, "98", "stop loss hit")]
    assert result.trades[0].position == 1
    assert_reconciles(result, cfg)


def test_a_step_is_a_limit_order_a_gap_above_it_fills_at_the_open():
    rows = [
        (100, 100, 100, 100),
        (100, 101, 99.5, 100.5),
        (103, 103.5, 102.8, 103),  # opens above step 1 (102): filled at 103, not at 102
        (103, 103, 103, 103),
    ]
    result = simulate(make_dsl(TWO_STEPS), bars_of(rows), equity_cfg())
    assert rows_of(result)[0] == (50, "103", "partial exit 1")


def test_two_steps_and_the_target_can_fill_on_one_bar_in_order():
    rows = [
        (100, 100, 100, 100),
        (100, 101, 99.5, 100.5),
        (101, 106.5, 100.5, 106),  # reaches 102, 104 and the target at 106
        (106, 106, 106, 106),
    ]
    cfg = equity_cfg()
    result = simulate(make_dsl(TWO_STEPS), bars_of(rows), cfg)
    assert rows_of(result) == [
        (50, "102", "partial exit 1"),
        (25, "104", "partial exit 2"),
        (25, "106", "target hit"),
    ]
    assert_reconciles(result, cfg)


def test_steps_are_not_tested_on_the_fill_bar():
    rows = [
        (100, 100, 100, 100),
        (100, 105, 99.5, 100.5),  # the fill bar already trades at 102 and 104: ignored
        (100.5, 100.8, 100.2, 100.5),
        (100.5, 100.5, 100.5, 100.5),
    ]
    result = simulate(make_dsl(TWO_STEPS), bars_of(rows), equity_cfg())
    assert rows_of(result) == [(100, "100.5", "MIS square-off at session end")]


def test_the_moved_stop_is_first_tested_on_the_next_bar():
    rows = [
        (100, 100, 100, 100),
        (100, 101, 99.5, 100.5),
        (100.5, 102.5, 99.5, 102),  # step 1 fills; this bar's own low (99.5) is below entry
        (102, 102.2, 100.5, 101),  # still above 100: the remainder stays
        (101, 101, 99.9, 100.2),  # now the stop at entry is hit
        (100.2, 100.2, 100.2, 100.2),
    ]
    result = simulate(make_dsl(TWO_STEPS, move_stop=True), bars_of(rows), equity_cfg())
    assert rows_of(result) == [
        (50, "102", "partial exit 1"),
        (50, "100", "stop at entry hit"),
    ]
    assert result.trades[1].exit_ts == bars_of(rows)[4].ts


@pytest.mark.parametrize(
    ("kwargs", "tail", "expected"),
    [
        ({}, [(102, 106.5, 101.5, 106), (106, 106, 106, 106)], (50, "106", "target hit")),
        ({}, [(102, 102.5, 97, 100.5), (100.5, 100.5, 100.5, 100.5)], (50, "98", "stop loss hit")),
        (
            {"move_stop": True},
            [(102, 102.5, 99, 100.5), (100.5, 100.5, 100.5, 100.5)],
            (50, "100", "stop at entry hit"),
        ),
        (
            {"trailing": ("percent", "1"), "target": None},
            # best high 105 -> trail 103.95; the next bar falls through it
            [(102, 105, 101.9, 104.5), (104.5, 104.6, 103, 103.5), (103.5, 103.5, 103.5, 103.5)],
            (50, "103.95", "trailing stop hit"),
        ),
        (
            {"exit": BELOW_100_3},
            [
                (102, 102.2, 100.15, 100.2),
                (100.6, 100.7, 100.5, 100.6),
                (100.6, 100.6, 100.6, 100.6),
            ],
            (50, "100.6", "exit rules satisfied"),
        ),
        (
            {"exit_time": "10:30"},
            # bars 0-3 are 09:15-10:00; the 10:30 bar is index 5, so bar 4 decides the exit
            [(102, 102.2, 101.5, 102), (102, 102.2, 101.8, 102), (101.9, 102, 101.8, 101.9)],
            (50, "101.9", "time exit"),
        ),
        (
            {},
            [(102, 102.2, 101.5, 102), (102, 102.2, 101.8, 102.1)],
            (50, "102.1", "MIS square-off at session end"),
        ),
    ],
    ids=["target", "stop", "stop-at-entry", "trailing", "rules", "time", "square-off"],
)
def test_the_remainder_leaves_through_every_existing_exit(kwargs, tail, expected):
    head = [(100, 100, 100, 100), (100, 101, 99.5, 100.5), (101, 102.5, 100.5, 102)]
    cfg = equity_cfg()
    result = simulate(make_dsl([("rr", "1", "50")], **kwargs), bars_of(head + tail), cfg)
    assert rows_of(result)[0] == (50, "102", "partial exit 1")
    assert rows_of(result)[-1] == expected
    assert len(result.trades) == 2
    assert_reconciles(result, cfg)


def test_step_levels_for_percent_points_and_atr_methods():
    atr = [{"id": "atr3", "type": "ATR", "params": {"period": 3}}]
    warm = [(100, 101, 99, 100)] * 5  # true range 2 on every bar -> ATR 2 at the signal bar
    rows = [
        *warm,
        (100, 100.4, 99.9, 100.2),
        (100.2, 107, 100.1, 100.2),
        (100.2, 100.2, 100.2, 100.2),
    ]
    steps = [("percent", "1", "20"), ("points", "2.5", "20"), ("atr", "2", "20")]
    dsl = make_dsl(steps, stop=("percent", "5"), target=None, indicators=atr)
    bars = bars_of(rows)
    # Bars 0-3 only warm up the ATR. Bar 4 decides, bar 5 fills at 100.
    result = simulate(dsl, bars, equity_cfg(), start_ts=bars[4].ts)
    assert rows_of(result)[:3] == [
        (20, "101", "partial exit 1"),  # 1 % of 100
        (20, "102.5", "partial exit 2"),  # 2.5 points
        (20, "104", "partial exit 3"),  # 2 x ATR(2)
    ]


def test_a_step_at_or_beyond_the_target_is_skipped_and_listed():
    # target 1 % = 101; the rr step at 1R (2 % stop) is 102, beyond the target.
    dsl = make_dsl([("rr", "1", "50")], target=("percent", "1"))
    result = simulate(dsl, bars_of(EXAMPLE), equity_cfg())
    assert rows_of(result)[0] == (100, "101", "target hit")
    assert any("its level is at or beyond the target" in s.reason for s in result.skipped)


def test_a_short_position_takes_its_steps_below_the_entry_and_releases_margin_pro_rata():
    rows = [
        (100, 100, 100, 100),
        (100, 100.5, 99.5, 100.2),  # short 150 at 100; stop 102, 1R = 2
        (100, 100.5, 97.9, 98),  # step 1 at 98: buy back 50
        (98, 100.5, 97.5, 100.3),  # stop moved to 100 is hit
        (100.3, 100.3, 100.15, 100.2),
    ]
    cfg = futures_cfg()
    dsl = make_dsl([("rr", "1", "40")], move_stop=True, qty="150", target=None, short=True)
    result = simulate(dsl, bars_of(rows), cfg)
    # 40 % of 150 is 60 -> one lot of 50.
    assert rows_of(result) == [(50, "98", "partial exit 1"), (100, "100", "stop at entry hit")]
    assert all(t.side == "SHORT" for t in result.trades)
    assert result.trades[0].gross_pnl == D(100)
    whole = margin_model_from_config().required(D(100) * 150, "NIFTY")
    assert result.trades[0].margin + result.trades[1].margin == whole
    assert result.trades[0].margin == (whole * 50 / 150).quantize(D("0.01"))
    assert_reconciles(result, cfg)


def test_a_long_futures_remainder_exits_at_expiry():
    day1 = [(100, 100, 100, 100), (100, 101, 99.5, 100.5), (101, 102.5, 100.5, 102)]
    day2 = [(102, 102.3, 101.5, 102), (102, 102.5, 101.5, 102.2)]
    cfg = futures_cfg(expiry=date(2026, 1, 6))
    cfg = SimConfig(**{**cfg.__dict__, "no_entry_days_before_expiry": 0})
    dsl = make_dsl([("rr", "1", "50")], qty="100", target=None)
    bars = bars_of(day1) + bars_of(day2, start=DAY1 + timedelta(days=1))
    result = simulate(dsl, bars, cfg)
    assert rows_of(result) == [(50, "102", "partial exit 1"), (50, "102.2", "EXPIRY")]
    assert_reconciles(result, cfg)


def test_equity_is_marked_on_the_remaining_quantity_after_a_partial_exit():
    cfg = equity_cfg()
    result = simulate(make_dsl(TWO_STEPS, move_stop=True), bars_of(EXAMPLE), cfg)
    first = result.trades[0]
    # After bar 2: 50 closed at 102, 50 still open and marked at the close of 102.
    open_entry_costs = IN_EQUITY_INTRADAY_V1.leg("BUY", D(10000)).total - first.buy_costs.total
    expected = cfg.initial_capital + first.net_pnl + 50 * (D(102) - D(100)) - open_entry_costs
    assert result.equity[2][1] == expected


def test_no_look_ahead_later_bars_do_not_change_earlier_partial_fills():
    base = bars_of(EXAMPLE)
    changed = bars_of([*EXAMPLE[:4], (104, 120, 104, 119), (119, 119, 119, 119)])
    dsl = make_dsl(TWO_STEPS, move_stop=True)
    first = simulate(dsl, base, equity_cfg())
    second = simulate(dsl, changed, equity_cfg())
    assert first.trades[:2] == second.trades[:2]
    assert first.equity[:4] == second.equity[:4]
    assert first.trades[2] != second.trades[2]


def test_a_partial_exit_run_is_reproducible():
    dsl = make_dsl(TWO_STEPS, move_stop=True)
    one = simulate(dsl, bars_of(EXAMPLE), equity_cfg())
    two = simulate(dsl, bars_of(EXAMPLE), equity_cfg())
    assert one.trades == two.trades and one.equity == two.equity and one.skipped == two.skipped


def test_the_daily_loss_limit_counts_partial_rows():
    result = simulate(make_dsl(TWO_STEPS, move_stop=True), bars_of(EXAMPLE), equity_cfg())
    assert sum(t.net_pnl for t in result.trades) > 0  # two winning rows and a scratch


def test_partial_exits_across_a_futures_rollover_are_refused():
    from app.fno.continuous import RawQuote

    bars = bars_of(EXAMPLE)
    quotes = {
        b.ts: RawQuote(
            contract_id="near",
            instrument_id="near",
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            expiry=date(2026, 1, 29),
        )
        for b in bars
    }
    roll = bars[2]
    quotes[roll.ts] = RawQuote(
        contract_id="far",
        instrument_id="far",
        open=roll.open,
        high=roll.high,
        low=roll.low,
        close=roll.close,
        expiry=date(2026, 2, 26),
        roll_from_id="near",
        roll_from_open=roll.open,
        roll_to_open=roll.open,
    )
    cfg = SimConfig(**{**futures_cfg().__dict__, "quotes": quotes})
    with pytest.raises(SimulationError, match="rollover"):
        simulate(make_dsl(TWO_STEPS, qty="100", target=None), bars, cfg)
