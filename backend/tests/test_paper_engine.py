"""Paper engine invariants (M6, docs/07 Part B). Pure: no database.

Covers: parity with the M5 simulator (closed trades), chunk-size and restart invariance,
idempotent re-advance, kill switch (entries blocked, exits still run, including when switched on
mid-position), max open positions, and trailing-stop refusal.
"""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, simulate
from app.paper.engine import EXIT, Block, EngineState, Fill, advance
from app.paper.risk import RULE_KILL_SWITCH, RULE_MAX_OPEN_POSITIONS, RiskLimits
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAYS = (
    datetime(2026, 1, 5, 3, 45, tzinfo=UTC),  # 09:15 IST
    datetime(2026, 1, 6, 3, 45, tzinfo=UTC),
    datetime(2026, 1, 7, 3, 45, tzinfo=UTC),
)
STEP = timedelta(minutes=15)
PER_DAY = 25  # 09:15 to 15:15 IST, 15m bars
CAPITAL = Decimal("100000")
ALWAYS = {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
NEVER = {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
EXIT_BELOW_99 = {"type": "compare", "left": "close", "op": "<", "right": {"const": "99"}}
OPEN = RiskLimits(
    kill_switch=False,
    max_order_qty=1000,
    max_notional=Decimal("1000000"),
    max_open_positions=10,
    other_open_positions=0,
)


def D(value) -> Decimal:
    return Decimal(str(value))


def make_dsl(
    *,
    exit=NEVER,
    stop=("percent", "1.5"),
    target=("rr", "2"),
    sizing=("fixed_qty", "10"),
    trailing=False,
) -> StrategyDSL:
    risk: dict = {
        "position_sizing": {"method": sizing[0], "value": sizing[1]},
        "stop_loss": {"method": stop[0], "value": stop[1]},
    }
    if target is not None:
        risk["target"] = {"method": target[0], "value": target[1]}
    if trailing:
        risk["trailing_stop"] = {"enabled": True, "method": "percent", "value": "1"}
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "paper test"},
            "context": {"timeframe": "15m"},
            "indicators": [],
            "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "exit": {"type": "group", "op": "AND", "conditions": [exit]},
            "risk": risk,
        }
    )


def config() -> SimConfig:
    return SimConfig(
        initial_capital=CAPITAL,
        slippage_bps=D("5"),
        lot_size=1,
        tick_size=D("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
    )


def market(days: int = 3, seed: int = 7) -> list[Bar]:
    """Deterministic random-walk 15m bars across `days` IST sessions."""
    rng = random.Random(seed)
    price = D("100")
    bars: list[Bar] = []
    for d in range(days):
        for k in range(PER_DAY):
            o = price
            c = max(D("1"), o + D(str(round(rng.uniform(-1.5, 1.5), 2))))
            h = max(o, c) + D(str(round(rng.uniform(0, 0.9), 2)))
            lo = min(o, c) - D(str(round(rng.uniform(0, 0.9), 2)))
            bars.append(
                Bar(ts=DAYS[d] + STEP * k, open=o, high=h, low=lo, close=c, volume=D("1000"))
            )
            price = c
    return bars


def drive(dsl, bars, chunk, from_ts, limits=OPEN, *, restart=True):
    """Feed growing prefixes of `bars` in steps of `chunk`, optionally round-tripping the state
    through JSON."""
    state = EngineState()
    cash = CAPITAL
    events: list = []
    n = len(bars)
    m = 0
    while True:
        m = min(n, m + chunk)
        if restart:
            state = EngineState.from_json(json.loads(json.dumps(state.to_json())))
        res = advance(dsl, bars[:m], state, config(), limits, cash, from_ts)
        events.extend(res.events)
        cash = res.cash
        if m == n:
            return events, state, cash


def fills(events, side=None):
    return [e for e in events if isinstance(e, Fill) and (side is None or e.side == side)]


VARIANTS = {
    "stop_and_target": dict(dsl=lambda: make_dsl()),
    "exit_rule": dict(dsl=lambda: make_dsl(exit=EXIT_BELOW_99, target=None, stop=("percent", "3"))),
}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("warm_index", [0, 10])
def test_closed_trades_match_the_m5_simulator(variant, warm_index):
    dsl = VARIANTS[variant]["dsl"]()
    bars = market()
    from_ts = bars[warm_index].ts
    sim = simulate(dsl, bars, config(), start_ts=from_ts)
    # The last bar is never processed by the paper engine, so trades closed on it are excluded
    # from the comparison.
    expected = [t for t in sim.trades if t.exit_ts < bars[-1].ts]
    events, _, _ = drive(dsl, bars, chunk=len(bars), from_ts=from_ts)
    actual = [e.trade for e in fills(events, "SELL")]
    assert actual, "the strategy should close at least one trade on this series"
    assert actual == expected


@pytest.mark.parametrize("chunk", [1, 7, 11])
def test_chunk_size_and_restarts_do_not_change_events_or_state(chunk):
    dsl = make_dsl()
    bars = market()
    from_ts = bars[0].ts
    whole_events, whole_state, whole_cash = drive(
        dsl, bars, chunk=len(bars), from_ts=from_ts, restart=False
    )
    events, state, cash = drive(dsl, bars, chunk=chunk, from_ts=from_ts, restart=True)
    assert events == whole_events
    assert cash == whole_cash
    assert state.to_json() == whole_state.to_json()


def test_reprocessing_the_same_bars_is_a_no_op():
    dsl = make_dsl()
    bars = market()
    from_ts = bars[0].ts
    _, state, cash = drive(dsl, bars, chunk=len(bars), from_ts=from_ts)
    before = state.to_json()
    again = advance(dsl, bars, state, config(), OPEN, cash, from_ts)
    assert again.events == []
    assert again.processed == 0
    assert again.cash == cash
    assert state.to_json() == before


def test_kill_switch_blocks_every_new_entry_and_places_no_buy():
    dsl = make_dsl()
    bars = market()
    killed = RiskLimits(
        kill_switch=True,
        max_order_qty=1000,
        max_notional=Decimal("1000000"),
        max_open_positions=10,
        other_open_positions=0,
    )
    events, _, cash = drive(dsl, bars, chunk=5, from_ts=bars[0].ts, limits=killed)
    assert fills(events, "BUY") == []
    assert [e for e in events if isinstance(e, Block) and e.rule == RULE_KILL_SWITCH], (
        "entries were attempted and blocked"
    )
    assert cash == CAPITAL


def test_kill_switch_turned_on_mid_position_still_lets_exits_run():
    dsl = make_dsl()
    bars = market()
    from_ts = bars[0].ts
    state = EngineState()
    cash = CAPITAL
    events: list = []
    m = 2
    while True:
        res = advance(dsl, bars[:m], state, config(), OPEN, cash, from_ts)
        events.extend(res.events)
        cash = res.cash
        if state.position is not None:
            break
        m += 1
        assert m < len(bars), "no position opened on this series"

    res = advance(
        dsl,
        bars,
        state,
        config(),
        RiskLimits(**{**OPEN.__dict__, "kill_switch": True}),
        cash,
        from_ts,
    )
    assert fills(res.events, "BUY") == [], "no new entry after the kill switch"
    assert [e for e in res.events if isinstance(e, Fill) and e.kind == EXIT], (
        "the open position still exits"
    )


def test_max_open_positions_blocks_entry_with_a_reason():
    dsl = make_dsl()
    bars = market()
    full = RiskLimits(
        kill_switch=False,
        max_order_qty=1000,
        max_notional=Decimal("1000000"),
        max_open_positions=1,
        other_open_positions=1,
    )
    events, _, _ = drive(dsl, bars, chunk=len(bars), from_ts=bars[0].ts, limits=full)
    assert fills(events, "BUY") == []
    assert any(
        isinstance(e, Block) and e.rule == RULE_MAX_OPEN_POSITIONS and e.side == "BUY"
        for e in events
    )


def test_trailing_stops_run_in_paper():
    """Full behaviour and backtest parity are in test_trailing_time_exit.py."""
    bars = market()
    result = advance(
        make_dsl(trailing=True), bars, EngineState(), config(), OPEN, CAPITAL, bars[0].ts
    )
    assert any(isinstance(e, Fill) for e in result.events)