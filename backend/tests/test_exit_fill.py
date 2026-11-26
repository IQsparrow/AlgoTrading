"""Stop and target fills (D83): one rule for the backtest simulator and the paper engine.

The pure rule is tested directly. Parity checks the engine against the simulator on the same
bars. The option-leg tests drive the paper engine with a stub live gate: the bid at the bar's
close, a refused quote that waits for the next bar, and a target that gaps above its level.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.exit_fill import STOP, TARGET, ExitFill, exit_fill, exit_reason
from app.backtest.simulator import SimConfig, simulate
from app.options.selection import OptionContract
from app.paper.engine import (
    EXIT,
    FORCE_REASON,
    Block,
    EngineState,
    Fill,
    Notice,
    OpenPosition,
    advance,
)
from app.paper.risk import RULE_FORCE_EXIT, RULE_QUOTE, RiskLimits
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY1 = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)  # 09:15 IST
STEP = timedelta(minutes=15)
CAPITAL = Decimal("100000")
ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
OPEN = RiskLimits(
    kill_switch=False,
    max_order_qty=1000,
    max_notional=Decimal("1000000"),
    max_open_positions=10,
    other_open_positions=0,
)
LEG = OptionContract(
    underlying="NIFTY",
    right="CE",
    strike=Decimal("24000"),
    expiry=date(2026, 1, 8),
    symbol="NIFTY26JAN24000CE",
)


def D(value) -> Decimal:
    return Decimal(str(value))


def ohlc(start: datetime, rows, step: timedelta = STEP) -> list[Bar]:
    return [
        Bar(
            ts=start + step * k,
            open=D(o),
            high=D(h),
            low=D(lo),
            close=D(c),
            volume=D("1000"),
        )
        for k, (o, h, lo, c) in enumerate(rows)
    ]


def make_dsl(*, target=None) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": "fixed_qty", "value": "10"},
        "stop_loss": {"method": "percent", "value": "2"},
    }
    if target is not None:
        risk["target"] = {"method": "percent", "value": target}
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "exit fill"},
            "context": {"timeframe": "15m"},
            "indicators": [],
            "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": risk,
        }
    )


def sim_config(live_fill=None, **extra) -> SimConfig:
    return SimConfig(
        initial_capital=CAPITAL,
        slippage_bps=D("0"),
        lot_size=1,
        tick_size=D("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
        live_fill=live_fill,
        **extra,
    )


def holding(
    entry_ts: datetime, *, stop: str, target: str | None = None, option: bool = True
) -> EngineState:
    value = D("100") * 10
    position = OpenPosition(
        qty=10,
        entry_price=D("100"),
        entry_ts=entry_ts,
        entry_value=value,
        buy_costs=IN_EQUITY_INTRADAY_V1.leg("BUY", value),
        stop=D(stop),
        target=None if target is None else D(target),
        min_low=D("100"),
        max_high=D("100"),
        side="LONG",
        instrument_id="leg-1",
        option_leg=LEG if option else None,
    )
    return EngineState(position=position)


def exits(events) -> list[Fill]:
    return [e for e in events if isinstance(e, Fill) and e.kind == EXIT]


# Pure rule ---------------------------------------------------------------------------------


def test_long_stop_fills_at_the_worse_of_the_level_and_the_bid():
    assert exit_fill(STOP, long_position=True, level=D("3.50"), bar_price=D("3.10")) == (
        ExitFill(D("3.10"), True)
    )
    assert exit_fill(STOP, long_position=True, level=D("3.50"), bar_price=D("3.60")) == (
        ExitFill(D("3.50"), False)
    )


def test_short_stop_buys_back_at_the_worse_of_the_level_and_the_ask():
    assert exit_fill(STOP, long_position=False, level=D("3.50"), bar_price=D("3.90")) == (
        ExitFill(D("3.90"), True)
    )
    assert exit_fill(STOP, long_position=False, level=D("3.50"), bar_price=D("3.40")) == (
        ExitFill(D("3.50"), False)
    )


def test_targets_fill_at_the_better_of_the_level_and_the_price_without_a_gap_tag():
    assert exit_fill(TARGET, long_position=True, level=D("4.00"), bar_price=D("4.30")) == (
        ExitFill(D("4.30"), False)
    )
    assert exit_fill(TARGET, long_position=False, level=D("2.00"), bar_price=D("1.80")) == (
        ExitFill(D("1.80"), False)
    )


def test_gap_through_is_the_only_tag_and_unknown_kinds_are_refused():
    assert exit_reason("stop loss hit", True) == "stop loss hit (gap through)"
    assert exit_reason("stop loss hit", False) == "stop loss hit"
    with pytest.raises(ValueError):
        exit_fill("EXPIRY", long_position=True, level=D("1"), bar_price=D("1"))


# Parity: the same bars, no live gate, must give the same stop fill in both loops -----------


def test_engine_and_simulator_fill_a_gapped_equity_stop_identically():
    rows = [(100, 100, 100, 100), (101, 101, 101, 101), (97, 98, 96, 97), (97, 97, 97, 97)]
    bars = ohlc(DAY1, rows)
    sim = simulate(make_dsl(), bars, sim_config()).trades[0]
    result = advance(make_dsl(), bars, EngineState(), sim_config(), OPEN, CAPITAL, bars[0].ts)
    stop_exit = exits(result.events)[0]
    assert stop_exit.price == sim.exit_price == D("97")
    assert stop_exit.reason == sim.exit_reason == "stop loss hit (gap through)"


# Paper-live option legs --------------------------------------------------------------------


def gate(*responses):
    """A stub live gate that answers in order and records each call."""
    queue = list(responses)
    calls: list[tuple[datetime, str]] = []

    def live_fill(ts, side, leg):
        calls.append((ts, side))
        return queue.pop(0)

    live_fill.calls = calls  # type: ignore[attr-defined]
    return live_fill


def test_a_stop_on_an_option_fills_at_the_bid_and_tags_a_gap():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (100, 101, 98, 99), (99, 99, 99, 99)])
    live = gate((D("97.5"), None))
    result = advance(make_dsl(), bars, holding(bars[0].ts, stop="99"), sim_config(live), OPEN,
                     CAPITAL, bars[0].ts)
    stop_exit = exits(result.events)[0]
    assert stop_exit.price == D("97.5")
    assert stop_exit.reason == "stop loss hit (gap through)"
    assert live.calls == [(bars[2].ts, "SELL")]  # the quote inside the bar, and a sell


def test_a_stop_on_an_option_with_the_bid_above_the_level_fills_at_the_level():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (100, 101, 98, 99), (99, 99, 99, 99)])
    result = advance(make_dsl(), bars, holding(bars[0].ts, stop="99"),
                     sim_config(gate((D("99.4"), None))), OPEN, CAPITAL, bars[0].ts)
    stop_exit = exits(result.events)[0]
    assert stop_exit.price == D("99")
    assert stop_exit.reason == "stop loss hit"


def test_a_touched_stop_without_a_usable_quote_waits_for_the_next_bar():
    rows = [(100, 100, 100, 100), (100, 101, 98, 99), (99, 100, 99, 99.5), (99, 99, 98.9, 99)]
    bars = ohlc(DAY1, rows)
    live = gate((None, "quote is 90s old; limit is 60s"), (D("98.2"), None))
    result = advance(make_dsl(), bars, holding(bars[0].ts, stop="99"), sim_config(live), OPEN,
                     CAPITAL, bars[0].ts)
    blocks = [e for e in result.events if isinstance(e, Block)]
    assert [b.rule for b in blocks] == [RULE_QUOTE]
    stop_exit = exits(result.events)[0]
    assert stop_exit.ts == bars[2].ts  # filled on the next bar, not the trigger bar
    assert stop_exit.price == D("98.2")
    assert stop_exit.reason == "stop loss hit (gap through)"


def test_a_target_that_gaps_above_the_level_fills_at_the_bid():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (100, 102, 100, 101), (101, 101, 101, 101)])
    result = advance(make_dsl(), bars, holding(bars[0].ts, stop="95", target="101.5"),
                     sim_config(gate((D("101.8"), None))), OPEN, CAPITAL, bars[0].ts)
    target_exit = exits(result.events)[0]
    assert target_exit.price == D("101.8")
    assert target_exit.reason == "target hit"


def test_an_equity_position_never_asks_the_live_gate():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (100, 101, 98, 99), (99, 99, 99, 99)])
    live = gate()
    result = advance(make_dsl(), bars, holding(bars[0].ts, stop="99", option=False),
                     sim_config(live), OPEN, CAPITAL, bars[0].ts)
    assert live.calls == []
    assert exits(result.events)[0].price == D("99")


def test_a_waiting_exit_keeps_its_level_and_reason_through_a_json_round_trip():
    bars = ohlc(DAY1, [(100, 100, 100, 100), (100, 101, 98, 99), (99, 99, 99, 99)])
    live = gate((None, "no two-sided quote before this bar"))
    state = holding(bars[0].ts, stop="99")
    advance(make_dsl(), bars, state, sim_config(live), OPEN, CAPITAL, bars[0].ts)
    restored = EngineState.from_json(state.to_json())
    assert restored.pending is not None
    assert restored.pending.exit_kind == STOP
    assert restored.pending.exit_level == D("99")
    assert restored.pending.exit_reason == "stop loss hit"


# Force exit on a held option without a usable quote (D89) ---------------------------------------


MINUTE = timedelta(minutes=1)


def never_quoted(ts, side, leg):
    return None, "no two-sided quote before this bar"


def test_a_held_option_without_a_usable_quote_is_force_exited_at_the_next_bars_open():
    bars = ohlc(DAY1, [(100, 100, 100, 100)] * 10, step=MINUTE)
    # Quotes are refused on the seven held bars 1-7; the eighth answers at the next open.
    live = gate(*([(None, "no quote")] * 7), (D("99.8"), None))
    state = holding(bars[0].ts, stop="50")
    config = sim_config(live, bar_span=MINUTE, force_exit_after=timedelta(minutes=5))
    result = advance(make_dsl(), bars, state, config, OPEN, CAPITAL, bars[0].ts)

    alerts = [e for e in result.events if isinstance(e, Notice)]
    # Silent for six minutes at bar 7 (the quote bar covers one minute): the alert fires there.
    assert [(a.ts, a.rule, a.decision) for a in alerts] == [(bars[7].ts, RULE_FORCE_EXIT, "ALERT")]
    forced = exits(result.events)
    assert len(forced) == 1
    # Decided at the close of bar 7, filled at the open of bar 8 (D45), not on the decision bar.
    assert forced[0].ts == bars[8].ts
    assert forced[0].price == D("99.8")
    assert forced[0].side == "SELL"
    assert forced[0].reason == FORCE_REASON
    assert live.calls[-1] == (bars[8].ts, "SELL")
    assert state.position is None


def test_a_forced_exit_of_a_short_option_buys_back_at_the_ask():
    bars = ohlc(DAY1, [(100, 100, 100, 100)] * 10, step=MINUTE)
    live = gate(*([(None, "no quote")] * 7), (D("100.2"), None))
    state = holding(bars[0].ts, stop="150")
    state.position.side = "SHORT"
    config = sim_config(live, bar_span=MINUTE, force_exit_after=timedelta(minutes=5))
    result = advance(make_dsl(), bars, state, config, OPEN, CAPITAL, bars[0].ts)

    forced = exits(result.events)
    assert [(f.ts, f.side, f.price, f.reason) for f in forced] == [
        (bars[8].ts, "BUY", D("100.2"), FORCE_REASON)
    ]
    assert live.calls[-1] == (bars[8].ts, "BUY")  # the ask side, as for any short cover


def test_a_forced_exit_waits_while_the_next_open_has_no_usable_quote():
    bars = ohlc(DAY1, [(100, 100, 100, 100)] * 12, step=MINUTE)
    # Refused through the decision bar and the next open, usable from the next held bar's quote.
    live = gate(*([(None, "no quote")] * 8), (D("99.5"), None), (D("99.5"), None))
    state = holding(bars[0].ts, stop="50")
    config = sim_config(live, bar_span=MINUTE, force_exit_after=timedelta(minutes=5))
    result = advance(make_dsl(), bars, state, config, OPEN, CAPITAL, bars[0].ts)

    assert [b.rule for b in result.events if isinstance(b, Block)][-1] == RULE_QUOTE
    forced = exits(result.events)
    assert [(f.ts, f.price, f.reason) for f in forced] == [(bars[9].ts, D("99.5"), FORCE_REASON)]
    assert len([e for e in result.events if isinstance(e, Notice)]) == 1  # one alert, not two


def test_the_force_exit_timer_is_off_when_disabled():
    bars = ohlc(DAY1, [(100, 100, 100, 100)] * 10, step=MINUTE)
    state = holding(bars[0].ts, stop="50")
    config = sim_config(never_quoted, bar_span=MINUTE, force_exit_after=None)
    result = advance(make_dsl(), bars, state, config, OPEN, CAPITAL, bars[0].ts)

    assert [e for e in result.events if isinstance(e, Notice)] == []
    assert exits(result.events) == []
    assert state.position is not None  # still held: no alert, no forced exit
