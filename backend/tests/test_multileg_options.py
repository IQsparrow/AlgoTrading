"""Multi-leg option positions in the Indian backtest (D111, docs/28 section 3).

Simulator-level tests on hand-made underlying bars. The premiums come from `TentPricer`, a test
pricer with simple arithmetic so every number can be checked by hand (the real model pricer and
real candles are exercised through the API in `test_d111_api.py`):

    premium = intrinsic value + max(0, 80 - |spot - strike| / 4)

NIFTY: strike step 50, lot 50, weekly expiry on Thursday. The window is Mon 26 to Thu 29 Oct 2026.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest

from app.backtest.multileg import MARGIN_NOTE, net_premium, simulate_multileg
from app.backtest.simulator import SimConfig, SimResult, SimulationError
from app.core.time import as_utc
from app.fno.costs import fno_cost_model
from app.fno.margin import margin_model_from_config
from app.live.errors import LiveDataGap
from app.live.premium import LiveOptionPricer
from app.options.pricer import OptionPricer, expiry_instant, settlement
from app.options.selection import OptionContract, Selection
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.validator import validate_dsl

MONDAY = datetime(2026, 10, 26, 3, 45, tzinfo=UTC)  # 09:15 IST
STEP = timedelta(minutes=15)
EXPIRY = date(2026, 10, 29)
LOT = 50
COSTS = fno_cost_model("OPT")
MARGIN = margin_model_from_config()
SIGNAL = {"type": "compare", "left": "volume", "op": ">", "right": {"const": "5000"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
QUIET = {"type": "compare", "left": "volume", "op": "<", "right": {"const": "500"}}

BULL_CALL = [("BUY", "CE", "ATM-1"), ("SELL", "CE", "ATM+1")]  # debit 50 at 24050
BEAR_CALL = [("SELL", "CE", "ATM-1"), ("BUY", "CE", "ATM+1")]  # credit 50 at 24050
LONG_STRADDLE = [("BUY", "CE", "ATM"), ("BUY", "PE", "ATM")]  # debit 160
SHORT_STRADDLE = [("SELL", "CE", "ATM"), ("SELL", "PE", "ATM")]  # credit 160
SHORT_STRANGLE = [("SELL", "CE", "ATM+2"), ("SELL", "PE", "ATM-2")]  # credit 110
IRON_CONDOR = [
    ("SELL", "CE", "ATM+1"),
    ("BUY", "CE", "ATM+3"),
    ("SELL", "PE", "ATM-1"),
    ("BUY", "PE", "ATM-3"),
]  # credit 50


def D(value) -> Decimal:
    return Decimal(str(value))


class TentPricer(OptionPricer):
    def premium(self, spot: Decimal, at: datetime, contract: OptionContract) -> Decimal:
        if as_utc(at) >= expiry_instant(contract.expiry):
            return settlement(contract.right, contract.strike, spot)
        gap = spot - contract.strike
        intrinsic = max(gap if contract.right == "CE" else -gap, Decimal(0))
        value = intrinsic + max(Decimal(0), Decimal(80) - abs(gap) / 4)
        return (value / D("0.05")).quantize(Decimal(1), rounding=ROUND_HALF_UP) * D("0.05")


def pricers(legs) -> list[OptionPricer]:
    return [
        TentPricer("NIFTY", selector=Selection(right, moneyness, "CURRENT_WEEK"))
        for _, right, moneyness, *_ in legs
    ]


def make_dsl(
    legs,
    *,
    stop=("percent", "40"),
    target=("percent", "40"),
    sizing=("fixed_qty", "50"),
    exit=NEVER,
    exit_time=None,
    max_risk=None,
) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": sizing[0], "value": sizing[1]},
        "stop_loss": {"method": stop[0], "value": stop[1]},
    }
    if target is not None:
        risk["target"] = {"method": target[0], "value": target[1]}
    if max_risk is not None:
        risk["max_risk_per_trade"] = max_risk
    context: dict = {"timeframe": "15m"}
    if exit_time is not None:
        context["exit_time"] = exit_time
    checked = validate_dsl(
        {
            "dsl_schema_version": "1.5",
            "meta": {"name": "legs"},
            "context": context,
            "indicators": [],
            "entry": {"type": "group", "op": "AND", "conditions": [SIGNAL]},
            "exit": {"type": "group", "op": "AND", "conditions": [exit]},
            "options": [
                {
                    "action": leg[0],
                    "right": leg[1],
                    "moneyness": leg[2],
                    "expiry": "CURRENT_WEEK",
                    "ratio": leg[3] if len(leg) > 3 else 1,
                }
                for leg in legs
            ],
            "risk": risk,
        }
    )
    assert checked.dsl is not None, checked.errors
    return checked.dsl


def cfg(capital="5000000", slippage="0", lots=None) -> SimConfig:
    return SimConfig(
        initial_capital=D(capital),
        slippage_bps=D(slippage),
        lot_size=LOT,
        tick_size=D("0.05"),
        cost_model=COSTS,
        segment="OPT",
        product="NRML",
        underlying="NIFTY",
        no_entry_days_before_expiry=1,
        margin_model=MARGIN,
        lots_override=lots,
    )


def bars_of(rows, start: datetime = MONDAY) -> list[Bar]:
    """Rows are (open, high, low, close) or (open, high, low, close, volume). Bar 0 carries the
    entry signal (volume 9999) unless a volume is given."""
    out = []
    for k, row in enumerate(rows):
        o, h, lo, c = row[:4]
        volume = row[4] if len(row) > 4 else (9999 if k == 0 else 1000)
        out.append(
            Bar(ts=start + STEP * k, open=D(o), high=D(h), low=D(lo), close=D(c), volume=D(volume))
        )
    return out


FLAT = (24050, 24050, 24050, 24050)
ENTRY = [FLAT, FLAT]  # bar 0 decides at 24050 (ATM 24050); bar 1 fills at 24050


def run(legs, rows, config: SimConfig | None = None, **dsl_kwargs) -> SimResult:
    return simulate_multileg(
        make_dsl(legs, **dsl_kwargs), bars_of(rows), config or cfg(), pricers(legs)
    )


def assert_reconciles(result: SimResult, config: SimConfig) -> None:
    """Flat at the end: the cash change is the sum of the positions' net results, and each
    position's result is the sum of its legs."""
    assert result.final_equity == config.initial_capital + sum(t.net_pnl for t in result.trades)
    for t in result.trades:
        assert t.gross_pnl == sum(leg.gross_pnl for leg in t.legs)
        assert t.costs == sum(leg.costs for leg in t.legs)
        assert t.net_pnl == sum(leg.net_pnl for leg in t.legs)


# ---------------------------------------------------------------------------------------------
# The four structures
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("legs", "side", "entry_price", "strikes"),
    [
        (BULL_CALL, "LONG", "50", [24000, 24100]),
        (LONG_STRADDLE, "LONG", "160", [24050, 24050]),
        (SHORT_STRADDLE, "SHORT", "160", [24050, 24050]),
        (SHORT_STRANGLE, "SHORT", "110", [24150, 23950]),
        (IRON_CONDOR, "SHORT", "50", [24100, 24200, 24000, 23900]),
    ],
    ids=["vertical-spread", "long-straddle", "short-straddle", "strangle", "iron-condor"],
)
def test_every_structure_enters_all_legs_at_one_bar_and_exits_them_together(
    legs, side, entry_price, strikes
):
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), (24060, 24060, 24060, 24060), FLAT]
    config = cfg()
    result = run(legs, rows, config, exit=QUIET, stop=("percent", "90"), target=None)
    bars = bars_of(rows)
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.position == 1 and trade.side == side
    assert trade.entry_price == D(entry_price) and trade.qty == LOT
    assert trade.entry_ts == bars[1].ts  # decided on bar 0, every leg filled at bar 1's open
    assert trade.exit_ts == bars[4].ts and trade.exit_reason == "exit rules satisfied"
    assert [leg.contract.strike for leg in trade.legs] == [D(s) for s in strikes]
    assert [(leg.action, leg.contract.right) for leg in trade.legs] == [(a, r) for a, r, _ in legs]
    assert all(leg.qty == LOT and leg.contract.expiry == EXPIRY for leg in trade.legs)
    assert_reconciles(result, config)


def test_a_ratio_multiplies_one_legs_quantity():
    legs = [("BUY", "CE", "ATM-1", 1), ("SELL", "CE", "ATM+1", 2)]
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), FLAT, FLAT]
    result = run(legs, rows, exit=QUIET, stop=("percent", "90"), target=None)
    trade = result.trades[0]
    assert [leg.qty for leg in trade.legs] == [50, 100]
    # 117.5 paid, 2 x 67.5 received: a net credit of 17.5 per unit.
    assert trade.side == "SHORT" and trade.entry_price == D("17.5")
    assert_reconciles(result, cfg())


# ---------------------------------------------------------------------------------------------
# Stop and target on the net premium
# ---------------------------------------------------------------------------------------------


def test_debit_spread_target_is_a_percent_of_the_debit_paid():
    # Debit 50; target 40 % -> 70, which the spread is worth at 24090 (it gains 0.5 per point).
    rows = [*ENTRY, (24060, 24100, 24055, 24095), FLAT]
    config = cfg()
    result = run(BULL_CALL, rows, config)
    trade = result.trades[0]
    assert trade.exit_reason == "target hit" and trade.exit_ts == bars_of(rows)[2].ts
    # Filled where the net premium first reaches 70, to within the tick rounding of each leg.
    assert D("70") <= trade.exit_price <= D("70.10")
    assert trade.gross_pnl == (trade.exit_price - 50) * LOT
    assert_reconciles(result, config)


def test_debit_spread_stop_is_a_percent_of_the_debit_paid():
    # Stop 40 % -> 30, the spread's value at 24010.
    rows = [*ENTRY, (24040, 24045, 24005, 24020), FLAT]
    config = cfg()
    result = run(BULL_CALL, rows, config)
    trade = result.trades[0]
    assert trade.exit_reason == "stop loss hit"
    assert D("29.90") <= trade.exit_price <= D("30")
    assert trade.gross_pnl < 0
    assert_reconciles(result, config)


def test_credit_spread_stop_is_the_cost_to_close_rising_by_a_percent_of_the_credit():
    # The worked example of docs/28 section 3.6. Credit 50; stop 40 % -> cost to close 70.
    rows = [*ENTRY, (24060, 24100, 24055, 24095), FLAT]
    config = cfg()
    result = run(BEAR_CALL, rows, config)
    trade = result.trades[0]
    assert trade.side == "SHORT" and trade.entry_price == D("50")
    assert trade.exit_reason == "stop loss hit"
    assert D("70") <= trade.exit_price <= D("70.10")
    assert trade.gross_pnl == (50 - trade.exit_price) * LOT  # a loss of about 1000
    assert_reconciles(result, config)


def test_credit_spread_target_is_the_cost_to_close_falling_by_a_percent_of_the_credit():
    rows = [*ENTRY, (24040, 24045, 24005, 24020), FLAT]
    result = run(BEAR_CALL, rows)
    trade = result.trades[0]
    assert trade.exit_reason == "target hit"
    assert D("29.90") <= trade.exit_price <= D("30")
    assert trade.gross_pnl > 0


def test_points_are_points_of_net_premium():
    rows = [*ENTRY, (24060, 24100, 24055, 24095), FLAT]
    result = run(BULL_CALL, rows, stop=("points", "30"), target=("points", "15"))
    trade = result.trades[0]
    assert trade.exit_reason == "target hit" and D("65") <= trade.exit_price <= D("65.10")


def test_the_stop_wins_when_one_bar_reaches_both_levels():
    # The bar trades from 24000 (worth 25, below the stop of 30) to 24100 (75, above the target).
    rows = [*ENTRY, (24050, 24100, 24000, 24050), FLAT]
    result = run(BULL_CALL, rows)
    assert result.trades[0].exit_reason == "stop loss hit"


def test_a_gap_through_the_stop_fills_every_leg_at_the_open():
    rows = [*ENTRY, (24000, 24010, 23990, 24000), FLAT]  # opens worth 25, under the stop of 30
    config = cfg()
    result = run(BULL_CALL, rows, config)
    trade = result.trades[0]
    assert trade.exit_reason == "stop loss hit (gap through)" and trade.exit_price == D("25")
    assert [leg.exit_price for leg in trade.legs] == [D("80"), D("55")]
    assert_reconciles(result, config)


def test_a_bar_that_opens_beyond_the_target_fills_at_the_better_open():
    rows = [*ENTRY, (24100, 24110, 24095, 24100), FLAT]  # opens worth 75, target 70
    result = run(BULL_CALL, rows)
    assert result.trades[0].exit_reason == "target hit"
    assert result.trades[0].exit_price == D("75")


def test_levels_are_not_tested_on_the_fill_bar():
    rows = [FLAT, (24050, 24100, 24000, 24050), FLAT, (24050, 24050, 24050, 24050, 100), FLAT, FLAT]
    result = run(BULL_CALL, rows, exit=QUIET)
    assert result.trades[0].exit_reason == "exit rules satisfied"


def test_a_leg_strike_inside_the_bar_is_priced_so_a_straddle_dip_is_not_missed():
    # A long straddle is cheapest AT its strike. Decided at 24050 (strike 24050), filled after a
    # gap at 24150 for 210. The next bar runs from 24170 down to 23930: at its open, high, low and
    # close the straddle is worth 215 to 220, but passing the strike it is worth 160, under the
    # stop of 168 (20 %).
    rows = [FLAT, (24150, 24150, 24150, 24150), (24160, 24170, 23930, 23940), FLAT]
    config = cfg()
    result = run(LONG_STRADDLE, rows, config, stop=("percent", "20"), target=None)
    trade = result.trades[0]
    assert trade.entry_price == D("210")
    assert trade.exit_reason == "stop loss hit" and trade.exit_ts == bars_of(rows)[2].ts
    assert D("167.90") <= trade.exit_price <= D("168")
    assert_reconciles(result, config)


# ---------------------------------------------------------------------------------------------
# Margin, sizing, costs
# ---------------------------------------------------------------------------------------------


def test_short_legs_block_the_margin_model_and_long_legs_their_premium_with_no_hedge_benefit():
    rows = [*ENTRY, FLAT, FLAT]
    config = cfg()
    result = run(BEAR_CALL, rows, config, stop=("percent", "90"), target=None)
    # Still open after the fill bar: equity point 1 is cash + blocked + unrealized.
    short_margin = MARGIN.option_required(D("117.5") * 50, D(24050) * 50, "SHORT", "NIFTY")
    assert short_margin == D("5875") + D("0.10") * 24050 * 50  # premium + 10 % of notional
    long_margin = D("67.5") * 50
    sell_costs = COSTS.leg("SELL", D("117.5") * 50)
    buy_costs = COSTS.leg("BUY", D("67.5") * 50)
    # No exit in these bars: the position is open at the end and equity only lost the costs.
    assert result.trades == []
    assert result.equity[1][1] == config.initial_capital - sell_costs.total - buy_costs.total
    # With less cash than the blocked capital plus costs the entry is refused whole.
    poor = cfg(capital=str(short_margin + long_margin))
    refused = run(BEAR_CALL, rows, poor, stop=("percent", "90"), target=None)
    assert refused.trades == [] and refused.equity[-1][1] == poor.initial_capital
    assert [s.reason for s in refused.skipped] == ["MARGIN: free cash is below required margin"]
    assert "No hedge benefit" in MARGIN_NOTE and "Conservative" in MARGIN_NOTE


def test_the_trade_row_reports_the_blocked_capital_per_leg():
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), FLAT, FLAT]
    trade = run(IRON_CONDOR, rows, exit=QUIET, stop=("percent", "90"), target=None).trades[0]
    for leg in trade.legs:
        if leg.action == "SELL":
            expected = MARGIN.option_required(
                leg.entry_price * leg.qty, D(24050) * leg.qty, "SHORT", "NIFTY"
            )
        else:
            expected = leg.entry_price * leg.qty
        assert leg.margin == expected
    assert trade.margin == sum(leg.margin for leg in trade.legs)


def test_each_leg_pays_its_own_costs_at_entry_and_exit():
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), (24060, 24060, 24060, 24060), FLAT]
    config = cfg(slippage="5")
    result = run(IRON_CONDOR, rows, config, exit=QUIET, stop=("percent", "90"), target=None)
    trade = result.trades[0]
    for leg in trade.legs:
        entry_side, exit_side = ("BUY", "SELL") if leg.action == "BUY" else ("SELL", "BUY")
        assert leg.entry_costs == COSTS.leg(entry_side, leg.entry_price * leg.qty)
        assert leg.exit_costs == COSTS.leg(exit_side, leg.exit_price * leg.qty)
    # Slippage works against every leg on a market fill: buys above the open, sells below it.
    bought, sold = trade.legs[1], trade.legs[0]
    assert bought.entry_price > D("42.5") and sold.entry_price < D("67.5")
    assert trade.buy_costs.total + trade.sell_costs.total == sum(leg.costs for leg in trade.legs)
    assert_reconciles(result, config)


@pytest.mark.parametrize(
    ("sizing", "lots", "capital", "expected_units"),
    [
        (("fixed_qty", "150"), None, "5000000", 150),
        (("fixed_qty", "50"), 4, "5000000", 200),  # an explicit lot count wins
        # 10 % of 5,000,000 = 500,000; one lot blocks 126,125 + 3,375 = 129,500 -> 3 lots
        (("percent_capital", "10"), None, "5000000", 150),
        # 0.5 % of 1,000,000 = 5,000 at risk; the stop risks 20 per unit = 1,000 per lot -> 5 lots
        (("risk_per_trade", "0.5"), None, "1000000", 250),
    ],
    ids=["fixed", "lots", "percent-capital", "risk-per-trade"],
)
def test_sizing_counts_whole_lots_of_the_structure(sizing, lots, capital, expected_units):
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), FLAT, FLAT]
    result = run(BEAR_CALL, rows, cfg(capital=capital, lots=lots), exit=QUIET, sizing=sizing)
    assert result.trades[0].qty == expected_units
    assert all(leg.qty == expected_units for leg in result.trades[0].legs)


def test_max_risk_per_trade_caps_the_lots():
    rows = [*ENTRY, FLAT, (24050, 24050, 24050, 24050, 100), FLAT, FLAT]
    # The stop risks 20 per unit, 1,000 per lot: a cap of 2,500 allows 2 lots, not 3.
    result = run(BEAR_CALL, rows, exit=QUIET, sizing=("fixed_qty", "150"), max_risk="2500")
    assert result.trades[0].qty == 100


def test_a_quantity_that_is_not_a_lot_multiple_is_skipped_with_a_reason():
    result = run(BEAR_CALL, [*ENTRY, FLAT, FLAT], sizing=("fixed_qty", "60"))
    assert result.trades == []
    assert result.skipped[0].reason == "LOT_SIZE: quantity is not a multiple of the lot size"


# ---------------------------------------------------------------------------------------------
# Expiry, time exit, slippage on market exits
# ---------------------------------------------------------------------------------------------


def week(levels_by_day) -> list[Bar]:
    """Three bars per day from Monday; `levels_by_day[d]` is that day's flat underlying level."""
    out: list[Bar] = []
    for d, level in enumerate(levels_by_day):
        day = bars_of([(level, level, level, level, 1000)] * 3, start=MONDAY + timedelta(days=d))
        out.extend(day)
    first = out[0]
    out[0] = Bar(first.ts, first.open, first.high, first.low, first.close, D(9999))
    return out


def test_a_position_held_to_expiry_settles_every_leg_at_intrinsic_value():
    bars = week([24050, 24060, 24070, 24080])  # Thursday closes at 24080
    config = cfg()
    dsl = make_dsl(BULL_CALL, stop=("percent", "90"), target=None)
    result = simulate_multileg(dsl, bars, config, pricers(BULL_CALL))
    trade = result.trades[0]
    assert trade.exit_reason == "EXPIRY" and trade.exit_ts == bars[-1].ts
    bought, sold = trade.legs
    assert bought.exit_price == D("80") and sold.exit_price == D("0")  # 24080 vs 24000 / 24100
    assert trade.exit_price == D("80")
    # Exercise STT on the long leg's intrinsic value; the short leg expires worthless.
    assert bought.exit_costs == COSTS.leg("SELL", D(80) * 50, intrinsic=D(80) * 50)
    assert sold.exit_costs == COSTS.leg("BUY", D(0))
    assert_reconciles(result, config)


def test_no_entry_is_taken_this_close_to_expiry():
    bars = week([24050, 24050, 24050, 24050])
    wednesday = bars[6]
    bars[0] = Bar(bars[0].ts, D(24050), D(24050), D(24050), D(24050), D(1000))
    bars[6] = Bar(wednesday.ts, D(24050), D(24050), D(24050), D(24050), D(9999))
    result = simulate_multileg(make_dsl(BULL_CALL), bars, cfg(), pricers(BULL_CALL))
    assert result.trades == []
    assert [s.reason for s in result.skipped] == ["EXPIRY: no new entries this close to expiry"]


def test_the_time_exit_closes_every_leg_at_the_next_open_with_slippage():
    rows = [*ENTRY, FLAT, FLAT, FLAT, FLAT]  # 09:15 ... 10:30; exit time 10:00 is bar 3
    config = cfg(slippage="10")
    result = run(
        SHORT_STRANGLE, rows, config, exit_time="10:00", stop=("percent", "90"), target=None
    )
    trade = result.trades[0]
    assert trade.exit_reason == "time exit" and trade.exit_ts == bars_of(rows)[3].ts
    # Sold at 55 less slippage, bought back at 55 plus slippage, on both legs.
    assert all(leg.entry_price == D("54.90") and leg.exit_price == D("55.10") for leg in trade.legs)
    assert trade.gross_pnl == D("-0.40") * LOT
    assert_reconciles(result, config)


def test_equity_is_marked_from_every_legs_close():
    rows = [*ENTRY, (24050, 24062, 24050, 24060), FLAT]
    config = cfg()
    result = run(BULL_CALL, rows, config, stop=("percent", "90"), target=None)
    entry_costs = COSTS.leg("BUY", D("117.5") * 50).total + COSTS.leg("SELL", D("67.5") * 50).total
    # At 24060 the spread is worth 55: an unrealized gain of 5 x 50.
    assert result.equity[2][1] == config.initial_capital - entry_costs + 250


# ---------------------------------------------------------------------------------------------
# Premium sources are never mixed; real premiums are tested at open and close only
# ---------------------------------------------------------------------------------------------


def real_pricers(legs, premiums) -> list[OptionPricer]:
    return [
        LiveOptionPricer(
            "NIFTY", premiums=premiums, selector=Selection(right, moneyness, "CURRENT_WEEK")
        )
        for _, right, moneyness in legs
    ]


def real_world(rows, legs, quotes):
    """`quotes[k]` gives each leg's (open, high, low, close) at bar k; a missing leg is None."""
    bars = bars_of(rows)
    selected = [p.select(D(24050), date(2026, 10, 26)) for p in real_pricers(legs, {})]
    premiums = {}
    for k, per_leg in quotes.items():
        for contract, candle in zip(selected, per_leg, strict=True):
            if candle is not None:
                premiums[(contract.symbol, bars[k].ts)] = tuple(D(x) for x in candle)
    return bars, real_pricers(legs, premiums)


def test_model_and_real_pricers_in_one_run_are_refused():
    mixed = [pricers(BULL_CALL)[0], real_pricers(BULL_CALL, {})[1]]
    with pytest.raises(SimulationError, match="never mixed"):
        simulate_multileg(make_dsl(BULL_CALL), bars_of([*ENTRY, FLAT]), cfg(), mixed)


def test_real_premiums_test_the_levels_at_the_open_and_the_close_only():
    rows = [*ENTRY, FLAT, FLAT, FLAT]
    flat = ((100, 100, 100, 100), (50, 50, 50, 50))
    quotes = {
        1: flat,
        # Long leg's high 130 and short leg's low 40 would make 90 (> target 70) if they were
        # added, but they are not from the same moment: open and close are both worth 50.
        2: ((100, 130, 95, 100), (50, 55, 40, 50)),
        3: ((100, 125, 100, 124), (50, 52, 50, 52)),  # the close is worth 72: target
        4: flat,
    }
    bars, live = real_world(rows, BULL_CALL, quotes)
    result = simulate_multileg(make_dsl(BULL_CALL), bars, cfg(), live)
    trade = result.trades[0]
    assert trade.exit_ts == bars[3].ts and trade.exit_reason == "target hit"
    assert [leg.exit_price for leg in trade.legs] == [D(124), D(52)]
    assert_reconciles(result, cfg())


def test_a_real_entry_with_one_leg_missing_enters_no_leg_at_all():
    rows = [*ENTRY, FLAT, FLAT]
    flat = ((100, 100, 100, 100), (50, 50, 50, 50))
    bars, live = real_world(rows, BULL_CALL, {1: (flat[0], None), 2: flat, 3: flat})
    result = simulate_multileg(make_dsl(BULL_CALL), bars, cfg(), live)
    assert result.trades == []
    assert result.equity[-1][1] == cfg().initial_capital  # nothing was bought or sold
    assert len(result.skipped) == 1 and result.skipped[0].reason.startswith("REAL_PREMIUM")
    assert "no leg is entered" in result.skipped[0].reason


def test_a_missing_real_premium_while_the_position_is_held_stops_the_run():
    rows = [*ENTRY, FLAT, FLAT]
    flat = ((100, 100, 100, 100), (50, 50, 50, 50))
    bars, live = real_world(rows, BULL_CALL, {1: flat, 2: (flat[0], None), 3: flat})
    with pytest.raises(LiveDataGap):
        simulate_multileg(make_dsl(BULL_CALL), bars, cfg(), live)


def test_a_real_run_never_asks_for_a_model_premium(monkeypatch):
    import app.options.pricer as pricer_module

    monkeypatch.setattr(
        pricer_module, "bs_price", lambda *a, **k: pytest.fail("the model priced a real run")
    )
    rows = [*ENTRY, FLAT, FLAT]
    flat = ((100, 100, 100, 100), (50, 50, 50, 50))
    stop = ((60, 60, 60, 60), (40, 40, 40, 40))  # worth 20 at the open: under the stop of 30
    bars, live = real_world(rows, BULL_CALL, {1: flat, 2: stop, 3: flat})
    result = simulate_multileg(make_dsl(BULL_CALL), bars, cfg(), live)
    assert result.trades[0].exit_reason == "stop loss hit (gap through)"


# ---------------------------------------------------------------------------------------------
# No look-ahead, reproducibility
# ---------------------------------------------------------------------------------------------


def test_contracts_are_chosen_from_the_decision_bar_not_from_the_fill_bar():
    # Bar 0 closes at 24050; bar 1 opens far away at 24400. The strikes still come from 24050.
    far = (24400, 24400, 24400, 24400)
    rows = [FLAT, far, (*far, 100), far, far]
    result = run(BULL_CALL, rows, stop=("percent", "99"), target=None, exit=QUIET)
    assert [leg.contract.strike for leg in result.trades[0].legs] == [D(24000), D(24100)]


def test_no_look_ahead_later_bars_do_not_change_what_already_happened():
    head = [*ENTRY, (24060, 24100, 24055, 24095)]
    one = run(BULL_CALL, [*head, FLAT, FLAT])
    two = run(BULL_CALL, [*head, (23000, 26000, 22000, 25000), (25000, 25000, 25000, 25000)])
    assert one.trades == two.trades
    assert one.equity[:3] == two.equity[:3]


def test_a_multi_leg_run_is_reproducible():
    rows = [*ENTRY, (24060, 24100, 24055, 24095), FLAT]
    one, two = run(IRON_CONDOR, rows), run(IRON_CONDOR, rows)
    assert one.trades == two.trades and one.equity == two.equity and one.skipped == two.skipped


def test_net_premium_signs():
    dsl = make_dsl(IRON_CONDOR)
    assert dsl.options is not None
    assert net_premium(dsl.options, [D("67.5"), D("42.5"), D("67.5"), D("42.5")]) == D("-50")


def test_the_single_leg_simulator_refuses_a_multi_leg_document():
    from app.backtest.simulator import simulate

    with pytest.raises(SimulationError, match="simulate_multileg"):
        simulate(make_dsl(BULL_CALL), bars_of([*ENTRY, FLAT]), cfg())
