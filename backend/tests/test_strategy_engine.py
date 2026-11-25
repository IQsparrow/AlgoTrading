"""Strategy rule engine (docs/06, docs/16): crossover semantics, warm-up, sessions, positions,
no look-ahead."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, evaluate
from app.strategies.templates import list_templates

# 2026-01-05 09:15 IST == 03:45 UTC
START = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)


def _bars(closes: list[Decimal | int], step_minutes: int = 15) -> list[Bar]:
    return [
        Bar(
            ts=START + timedelta(minutes=step_minutes * k),
            open=Decimal(c),
            high=Decimal(c),
            low=Decimal(c),
            close=Decimal(c),
            volume=Decimal("1000"),
        )
        for k, c in enumerate(closes)
    ]


def _dsl(
    entry: list[dict], exit_: list[dict], indicators: list[dict] | None = None, session=None
) -> StrategyDSL:
    raw = copy.deepcopy(list_templates()[0]["dsl_json"])
    raw["indicators"] = indicators or []
    raw["entry"] = {"type": "group", "op": "AND", "conditions": entry}
    raw["exit"] = {"type": "group", "op": "AND", "conditions": exit_}
    raw["context"]["session_filter"] = session
    return StrategyDSL.model_validate(raw)


def _summary(signals) -> list[tuple[int, str]]:
    return [(s.index, s.type) for s in signals]


def _assert_alternates(signals) -> None:
    types = [s.type for s in signals]
    expected = ["ENTER_LONG", "EXIT"] * len(types)
    assert types == expected[: len(types)], (
        "signals must alternate ENTER_LONG, EXIT starting with ENTER_LONG"
    )


def test_compare_rule_fires_on_bar_close_and_exits():
    dsl = _dsl(
        entry=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "100"}}],
        exit_=[{"type": "compare", "left": "close", "op": "<", "right": {"const": "100"}}],
    )
    signals = evaluate(dsl, _bars([99, 101, 102, 98, 101]))
    assert _summary(signals) == [(1, "ENTER_LONG"), (3, "EXIT"), (4, "ENTER_LONG")]


def test_crossover_fires_only_on_the_crossing_bar():
    dsl = _dsl(
        entry=[
            {"type": "crossover", "left": "close", "right": {"const": "100"}, "direction": "above"}
        ],
        exit_=[
            {"type": "crossover", "left": "close", "right": {"const": "100"}, "direction": "below"}
        ],
    )
    signals = evaluate(dsl, _bars([99, 101, 102, 98, 101]))
    assert _summary(signals) == [(1, "ENTER_LONG"), (3, "EXIT"), (4, "ENTER_LONG")]


def test_crossover_does_not_fire_when_already_above():
    dsl = _dsl(
        entry=[
            {"type": "crossover", "left": "close", "right": {"const": "100"}, "direction": "above"}
        ],
        exit_=[{"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}],
    )
    assert evaluate(dsl, _bars([101, 102, 103])) == []


def test_indicator_warmup_is_never_true():
    dsl = _dsl(
        entry=[{"type": "compare", "left": "ema3", "op": ">", "right": {"const": "0"}}],
        exit_=[{"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}],
        indicators=[{"id": "ema3", "type": "EMA", "params": {"period": 3}}],
    )
    signals = evaluate(dsl, _bars([10, 11, 12, 13]))
    assert _summary(signals) == [(2, "ENTER_LONG")]


def test_group_or_fires_when_either_side_holds():
    raw = copy.deepcopy(list_templates()[0]["dsl_json"])
    raw["entry"] = {
        "type": "group",
        "op": "OR",
        "conditions": [
            {"type": "compare", "left": "close", "op": ">", "right": {"const": "200"}},
            {"type": "compare", "left": "close", "op": "<", "right": {"const": "100"}},
        ],
    }
    raw["exit"] = {
        "type": "group",
        "op": "AND",
        "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "150"}}],
    }
    dsl = StrategyDSL.model_validate(raw)
    signals = evaluate(dsl, _bars([90, 120, 160, 120, 50]))
    assert _summary(signals) == [(0, "ENTER_LONG"), (2, "EXIT"), (4, "ENTER_LONG")]


def test_session_filter_blocks_entries_outside_the_window():
    # 26 bars from 09:15 to 15:00 IST. Entry and exit are both always true, so the position flips
    # every bar.
    dsl = _dsl(
        entry=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
        exit_=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
        session={"start": "09:15", "end": "10:00"},
    )
    bars = _bars([100 + k for k in range(26)])
    signals = evaluate(dsl, bars)
    entries = [s for s in signals if s.type == "ENTER_LONG"]
    assert entries, "expected entries inside the session window"
    for s in entries:
        local_minutes = (s.ts.hour * 60 + s.ts.minute + 330) % (24 * 60)  # IST = UTC + 05:30
        assert 9 * 60 + 15 <= local_minutes < 10 * 60
    _assert_alternates(signals)


def test_no_entry_while_already_long():
    dsl = _dsl(
        entry=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
        exit_=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "1000"}}],
    )
    signals = evaluate(dsl, _bars([10, 11, 12, 13]))
    assert _summary(signals) == [(0, "ENTER_LONG")]


def test_evaluation_is_deterministic_and_empty_safe():
    dsl = _dsl(
        entry=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "100"}}],
        exit_=[{"type": "compare", "left": "close", "op": "<", "right": {"const": "100"}}],
    )
    bars = _bars([99, 101, 102, 98, 101])
    assert evaluate(dsl, bars) == evaluate(dsl, bars)
    assert evaluate(dsl, []) == []


def test_non_ascending_bars_are_rejected():
    dsl = _dsl(
        entry=[{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
        exit_=[{"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}],
    )
    with pytest.raises(ValueError):
        evaluate(dsl, list(reversed(_bars([1, 2, 3]))))


def _ema_cross_dsl() -> StrategyDSL:
    return _dsl(
        indicators=[
            {"id": "fast", "type": "EMA", "params": {"period": 3}},
            {"id": "slow", "type": "EMA", "params": {"period": 5}},
            {"id": "rsi", "type": "RSI", "params": {"period": 5}},
        ],
        entry=[
            {"type": "crossover", "left": "fast", "right": "slow", "direction": "above"},
            {"type": "compare", "left": "rsi", "op": ">", "right": {"const": "45"}},
        ],
        exit_=[{"type": "crossover", "left": "fast", "right": "slow", "direction": "below"}],
    )


def test_prefix_invariance_no_look_ahead():
    """The signal at bar i must not change when later bars are supplied (replay relies on this)."""
    closes = [100 + ((k * 37) % 11) - 5 for k in range(60)]
    bars = _bars(closes)
    dsl = _ema_cross_dsl()
    full = evaluate(dsl, bars)
    assert full, "fixture must produce at least one signal"
    for k in range(10, len(bars) + 1):
        partial = evaluate(dsl, bars[:k])
        expected = [s for s in full if s.index < k]
        assert partial == expected, f"signals changed when history was cut at bar {k}"
