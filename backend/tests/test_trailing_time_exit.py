"""Trailing stop and time exit (D99): same behaviour in the backtest simulator and the paper
engine, no look-ahead inside a bar, and state that survives a restart."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.backtest.simulator import (
    TIME_EXIT,
    TRAIL_HIT,
    _Open,
    ratchet_stop,
    simulate,
    time_exit_due,
)
from app.core.time import to_ist
from app.paper.engine import EngineState, Fill
from app.signals.sources import QueuedSignal, QueuedSignals
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.validator import validate_dsl
from tests.test_paper_engine import (
    ALWAYS,
    CAPITAL,
    NEVER,
    OPEN,
    D,
    advance,
    config,
    drive,
    fills,
    market,
)

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)  # 09:15 IST
STEP = timedelta(minutes=15)


def dsl(*, trailing=None, exit_time=None, stop="50", target=None, entry=ALWAYS, version=None):
    risk: dict = {
        "position_sizing": {"method": "fixed_qty", "value": "10"},
        "stop_loss": {"method": "percent", "value": stop},
    }
    if target is not None:
        risk["target"] = {"method": "rr", "value": target}
    if trailing is not None:
        risk["trailing_stop"] = {"enabled": True, "method": trailing[0], "value": trailing[1]}
    context: dict = {"timeframe": "15m"}
    if exit_time is not None:
        context["exit_time"] = exit_time
    indicators = []
    if trailing is not None and trailing[0] == "atr":
        indicators = [{"id": "atr3", "type": "ATR", "params": {"period": 3}}]
    return StrategyDSL.model_validate(
        {
            "dsl_schema_version": version or ("1.3" if exit_time else "1.0"),
            "meta": {"name": "t"},
            "context": context,
            "indicators": indicators,
            "entry": {"type": "group", "op": "AND", "conditions": [entry]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": risk,
        }
    )


def bars_from(rows) -> list[Bar]:
    return [
        Bar(ts=DAY + STEP * k, open=D(o), high=D(h), low=D(lo), close=D(c), volume=D(1000))
        for k, (o, h, lo, c) in enumerate(rows)
    ]


def position(side="LONG", stop="90", high="100", low="100") -> _Open:
    from app.backtest.costs import IN_EQUITY_INTRADAY_V1

    costs = IN_EQUITY_INTRADAY_V1.leg("BUY", D(1000))
    return _Open(
        qty=10,
        entry_price=D(100),
        entry_ts=DAY,
        entry_index=0,
        entry_value=D(1000),
        buy_costs=costs,
        stop=D(stop),
        target=None,
        min_low=D(low),
        max_high=D(high),
        side=side,
    )


# ------------------------------------------------------------------ the ratchet itself


def test_a_long_trailing_stop_only_moves_up():
    strategy = dsl(trailing=("percent", "2"))
    pos = position(stop="90", high="110")
    ratchet_stop(strategy, pos, {}, None, 0, D("0.05"))
    assert pos.stop == D("107.80") and pos.trailed is True  # 110 less 2%
    pos.max_high = D("110")  # price fell back; the best high is unchanged
    ratchet_stop(strategy, pos, {}, None, 1, D("0.05"))
    assert pos.stop == D("107.80")
    pos.max_high = D("120")
    ratchet_stop(strategy, pos, {}, None, 2, D("0.05"))
    assert pos.stop == D("117.60")


def test_a_trail_below_the_entry_stop_leaves_it_alone():
    pos = position(stop="99", high="100")
    ratchet_stop(dsl(trailing=("percent", "2")), pos, {}, None, 0, D("0.05"))
    assert pos.stop == D("99") and pos.trailed is False


def test_a_short_trailing_stop_only_moves_down():
    strategy = dsl(trailing=("percent", "2"))
    pos = position(side="SHORT", stop="110", low="90")
    ratchet_stop(strategy, pos, {}, None, 0, D("0.05"))
    assert pos.stop == D("91.80") and pos.trailed is True  # 90 plus 2%
    pos.min_low = D("95")
    ratchet_stop(strategy, pos, {}, None, 1, D("0.05"))
    assert pos.stop == D("91.80")


def test_an_atr_trail_uses_the_bars_atr_and_waits_for_warm_up():
    strategy = dsl(trailing=("atr", "2"))
    pos = position(stop="90", high="110")
    values = {"atr3": {"value": [None, D("1.5")]}}
    ratchet_stop(strategy, pos, values, "atr3", 0, D("0.05"))
    assert pos.stop == D("90")  # no ATR yet
    ratchet_stop(strategy, pos, values, "atr3", 1, D("0.05"))
    assert pos.stop == D("107.00")  # 110 less 2 x 1.5


def test_a_disabled_trail_does_nothing():
    pos = position(stop="90", high="200")
    ratchet_stop(dsl(), pos, {}, None, 0, D("0.05"))
    assert pos.stop == D("90")


# ------------------------------------------------------------------ in the simulator


def test_no_look_ahead_inside_a_bar_then_the_trailing_stop_exits():
    """Bar 2 makes a new high of 110 and also dips to 101. The trail (2%) from 110 is 107.80,
    above that dip, but the bar's own high must not raise the stop that its own low hits. The
    stop is tested from bar 3 on, where the open has already gapped below it."""
    rows = [
        (100, 100, 100, 100),  # decision bar
        (100, 101, 100, 101),  # entry fills at the open
        (101, 110, 101, 109),  # new high; stop becomes 107.80 after this bar
        (106, 106, 105, 105),  # opens below the trailed stop: exit at the open
        (105, 105, 105, 105),
        (105, 105, 105, 105),
    ]
    result = simulate(dsl(trailing=("percent", "2")), bars_from(rows), config())
    trade = result.trades[0]
    assert trade.exit_ts == DAY + STEP * 3
    assert trade.exit_reason.startswith(TRAIL_HIT)
    assert trade.exit_price < D("107.80")  # gapped through: filled near the open, not the level

    untrailed = simulate(dsl(), bars_from(rows), config())
    assert untrailed.trades[0].exit_ts != trade.exit_ts  # without a trail it is held to the close


def test_changing_later_bars_does_not_change_an_earlier_trailing_exit():
    bars = market()
    strategy = dsl(trailing=("percent", "1"), stop="3")
    first = simulate(strategy, bars, config()).trades
    cut = len(bars) // 2
    shifted = bars[:cut] + [
        Bar(
            ts=b.ts,
            open=b.open + 5,
            high=b.high + 5,
            low=b.low + 5,
            close=b.close + 5,
            volume=b.volume,
        )
        for b in bars[cut:]
    ]
    second = simulate(strategy, shifted, config()).trades
    early = [t for t in first if t.exit_ts < bars[cut - 1].ts]
    assert early, "there should be trades closed before the change"
    assert [t for t in second if t.exit_ts < bars[cut - 1].ts] == early
    assert first != second  # the change is visible later, so the check above is not vacuous


# ------------------------------------------------------------------ time exit


def test_time_exit_due_reads_ist():
    strategy = dsl(exit_time="14:30")
    assert time_exit_due(strategy, DAY + timedelta(hours=5)) is False  # 14:15 IST
    assert time_exit_due(strategy, DAY + timedelta(hours=5, minutes=15)) is True  # 14:30 IST
    assert time_exit_due(dsl(), DAY + timedelta(hours=6)) is False


def test_the_time_exit_closes_at_the_first_bar_at_or_after_it_and_blocks_later_entries():
    bars = market(days=2)
    result = simulate(dsl(exit_time="14:30"), bars, config())
    assert len(result.trades) == 2  # one per day
    for trade in result.trades:
        assert trade.exit_reason == TIME_EXIT
        assert to_ist(trade.exit_ts).strftime("%H:%M") == "14:30"
        assert to_ist(trade.entry_ts).strftime("%H:%M") == "09:30"


def test_time_exit_validation():
    def raw(**context):
        return {
            "dsl_schema_version": context.pop("version", "1.3"),
            "meta": {"name": "t"},
            "context": {"timeframe": "15m", **context},
            "indicators": [],
            "entry": {"type": "group", "op": "AND", "conditions": [ALWAYS]},
            "exit": {"type": "group", "op": "AND", "conditions": [NEVER]},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "1"},
                "stop_loss": {"method": "percent", "value": "1"},
            },
        }

    assert validate_dsl(raw(exit_time="15:00")).valid
    assert validate_dsl(raw()).valid  # 1.3 without a time exit is fine
    assert not validate_dsl(raw(exit_time="15:00", version="1.0")).valid
    assert not validate_dsl(raw(exit_time="25:00")).valid
    bad = raw(exit_time="09:15", session_filter={"start": "09:20", "end": "15:00"})
    assert not validate_dsl(bad).valid
    with pytest.raises(PydanticValidationError):
        dsl(exit_time="15:00", version="1.2")


# ------------------------------------------------------------------ backtest and paper agree


VARIANTS = {
    "trailing_percent": lambda: dsl(trailing=("percent", "1"), stop="3"),
    "trailing_with_target": lambda: dsl(trailing=("percent", "1.5"), stop="2", target="2"),
    "trailing_atr": lambda: dsl(trailing=("atr", "2"), stop="3"),
    "time_exit": lambda: dsl(exit_time="13:00"),
    "time_exit_and_trailing": lambda: dsl(exit_time="14:00", trailing=("percent", "1"), stop="3"),
}


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("warm_index", [0, 10])
def test_paper_trades_match_the_backtest(variant, warm_index):
    strategy = VARIANTS[variant]()
    bars = market()
    from_ts = bars[warm_index].ts
    sim = simulate(strategy, bars, config(), start_ts=from_ts)
    expected = [t for t in sim.trades if t.exit_ts < bars[-1].ts]
    events, _, _ = drive(strategy, bars, chunk=len(bars), from_ts=from_ts)
    actual = [e.trade for e in fills(events, "SELL")]
    assert actual, "the strategy should close at least one trade on this series"
    assert actual == expected
    if "trailing" in variant:
        assert any(t.exit_reason.startswith(TRAIL_HIT) for t in actual)
    if "time_exit" in variant:
        assert any(t.exit_reason == TIME_EXIT for t in actual)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
@pytest.mark.parametrize("chunk", [1, 7])
def test_bar_by_bar_with_restarts_equals_one_pass(variant, chunk):
    """The trailed stop and a pending time exit are saved in the engine state."""
    strategy = VARIANTS[variant]()
    bars = market()
    whole = drive(strategy, bars, chunk=len(bars), from_ts=bars[0].ts, restart=False)
    stepped = drive(strategy, bars, chunk=chunk, from_ts=bars[0].ts, restart=True)
    assert stepped[0] == whole[0]
    assert stepped[2] == whole[2]
    assert stepped[1].to_json() == whole[1].to_json()


def test_an_outside_entry_signal_after_the_exit_time_is_not_taken():
    bars = market(days=1)
    strategy = dsl(exit_time="11:00")
    late = next(b for b in bars if to_ist(b.ts).strftime("%H:%M") == "12:00")
    early = next(b for b in bars if to_ist(b.ts).strftime("%H:%M") == "09:45")
    signals = [
        QueuedSignal("late", "ENTER_LONG", late.ts),
        QueuedSignal("early", "ENTER_LONG", early.ts),
    ]
    queue = QueuedSignals(bars, signals)
    result = advance(
        strategy, bars, EngineState(), config(), OPEN, CAPITAL, bars[0].ts, signals=queue
    )
    buys = [e for e in result.events if isinstance(e, Fill) and e.side == "BUY"]
    assert len(buys) == 1 and queue.used == {"early"}
    sells = [e for e in result.events if isinstance(e, Fill) and e.side == "SELL"]
    assert sells[0].trade.exit_reason == TIME_EXIT
