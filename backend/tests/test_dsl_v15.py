"""Rule-document version 1.5 (D111, docs/28): partial exits and option legs. Good and bad
documents, the version gate, and that every finding names its path."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError as PydanticValidationError

from app.strategies.dsl import StrategyDSL
from app.strategies.validator import validate_dsl

ALWAYS = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
}


def base(version: str = "1.5") -> dict:
    return {
        "dsl_schema_version": version,
        "meta": {"name": "v15"},
        "context": {"timeframe": "15m"},
        "indicators": [],
        "entry": copy.deepcopy(ALWAYS),
        "exit": copy.deepcopy(ALWAYS),
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "100"},
            "stop_loss": {"method": "percent", "value": "2"},
            "target": {"method": "rr", "value": "3"},
        },
    }


def step(method: str, value: str, close_percent: str) -> dict:
    return {"method": method, "value": value, "close_percent": close_percent}


def partial_doc(steps: list[dict] | None = None, **extra) -> dict:
    doc = base()
    doc["risk"]["partial_exits"] = {
        "steps": steps if steps is not None else [step("rr", "1", "50"), step("rr", "2", "25")],
        **extra,
    }
    return doc


def leg(action: str, right: str, moneyness: str, expiry: str = "CURRENT_WEEK", **extra) -> dict:
    return {"action": action, "right": right, "moneyness": moneyness, "expiry": expiry, **extra}


VERTICAL = [leg("BUY", "CE", "ATM"), leg("SELL", "CE", "ATM+2")]
STRADDLE = [leg("SELL", "CE", "ATM"), leg("SELL", "PE", "ATM")]
STRANGLE = [leg("SELL", "CE", "ATM+2"), leg("SELL", "PE", "ATM-2")]
IRON_CONDOR = [
    leg("SELL", "CE", "ATM+1"),
    leg("BUY", "CE", "ATM+3"),
    leg("SELL", "PE", "ATM-1"),
    leg("BUY", "PE", "ATM-3"),
]


def legs_doc(legs: list[dict] | None = None) -> dict:
    doc = base()
    doc["options"] = copy.deepcopy(legs if legs is not None else VERTICAL)
    doc["risk"] = {
        "position_sizing": {"method": "fixed_qty", "value": "50"},
        "stop_loss": {"method": "percent", "value": "40"},
        "target": {"method": "percent", "value": "60"},
    }
    return doc


def paths(doc: dict) -> list[str]:
    result = validate_dsl(doc)
    assert not result.valid
    return [e.path for e in result.errors]


def messages(doc: dict) -> str:
    return " | ".join(f"{e.path}: {e.message}" for e in validate_dsl(doc).errors)


# ---------------------------------------------------------------- good documents


def test_a_partial_exit_document_is_valid():
    result = validate_dsl(partial_doc(move_stop_to_entry=True))
    assert result.valid, result.errors
    assert result.dsl is not None and result.dsl.risk.partial_exits is not None
    assert result.dsl.risk.partial_exits.move_stop_to_entry is True
    assert [s.close_percent for s in result.dsl.risk.partial_exits.steps] == [50, 25]


@pytest.mark.parametrize("legs", [VERTICAL, STRADDLE, STRANGLE, IRON_CONDOR])
def test_the_four_structures_can_be_written(legs):
    result = validate_dsl(legs_doc(legs))
    assert result.valid, result.errors
    assert result.dsl is not None and result.dsl.options is not None
    assert all(item.ratio == 1 for item in result.dsl.options)


def test_a_ratio_and_a_wide_credit_stop_are_allowed():
    doc = legs_doc([leg("BUY", "CE", "ATM"), leg("SELL", "CE", "ATM+2", ratio=2)])
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "150"}  # 1.5 x the credit
    assert validate_dsl(doc).valid


def test_version_1_5_may_use_everything_before_it():
    doc = partial_doc()
    doc["context"]["exit_time"] = "15:00"
    doc["short_entry"] = copy.deepcopy(ALWAYS)
    doc["short_exit"] = copy.deepcopy(ALWAYS)
    assert validate_dsl(doc).valid
    doc = partial_doc([step("percent", "10", "50")])
    doc["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "25"}
    assert validate_dsl(doc).valid, messages(doc)


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "1.3", "1.4"])
def test_older_documents_stay_valid_and_do_not_gain_the_features(version):
    result = validate_dsl(base(version))
    assert result.valid
    assert result.dsl is not None
    assert result.dsl.options is None and result.dsl.risk.partial_exits is None


# ---------------------------------------------------------------- the version gate


@pytest.mark.parametrize("version", ["1.0", "1.4"])
def test_partial_exits_need_version_1_5(version):
    doc = partial_doc()
    doc["dsl_schema_version"] = version
    assert paths(doc) == ["risk.partial_exits"]
    assert "requires dsl_schema_version 1.5" in messages(doc)
    with pytest.raises(PydanticValidationError, match="requires dsl_schema_version 1.5"):
        StrategyDSL.model_validate(doc)


@pytest.mark.parametrize("version", ["1.2", "1.4"])
def test_option_legs_need_version_1_5(version):
    doc = legs_doc()
    doc["dsl_schema_version"] = version
    assert paths(doc) == ["options"]
    with pytest.raises(PydanticValidationError, match="requires dsl_schema_version 1.5"):
        StrategyDSL.model_validate(doc)


def test_an_unknown_version_is_still_rejected():
    doc = base("1.7")
    assert paths(doc) == ["dsl_schema_version"]


# ---------------------------------------------------------------- bad partial exits


def test_at_most_three_steps_and_at_least_one():
    four = [step("rr", str(n), "10") for n in (1, 2, 3, 4)]
    assert paths(partial_doc(four)) == ["risk.partial_exits.steps"]
    assert paths(partial_doc([])) == ["risk.partial_exits.steps"]


def test_the_percents_must_add_up_to_less_than_100():
    doc = partial_doc([step("rr", "1", "60"), step("rr", "2", "40")])
    assert paths(doc) == ["risk.partial_exits.steps"]
    assert "adds up to 100" in messages(doc)


@pytest.mark.parametrize("bad", ["0", "100", "-5"])
def test_one_steps_percent_is_above_0_and_below_100(bad):
    assert paths(partial_doc([step("rr", "1", bad)])) == [
        "risk.partial_exits.steps[0].close_percent"
    ]


def test_a_float_is_refused_like_every_other_number():
    doc = partial_doc()
    doc["risk"]["partial_exits"]["steps"][0]["close_percent"] = 50.0
    assert paths(doc) == ["risk.partial_exits.steps[0].close_percent"]


def test_steps_must_be_in_increasing_distance():
    doc = partial_doc([step("rr", "2", "30"), step("rr", "1", "30")])
    assert paths(doc) == ["risk.partial_exits.steps[1].value"]
    assert "increasing distance" in messages(doc)
    same = partial_doc([step("rr", "1", "30"), step("rr", "1", "30")])
    assert paths(same) == ["risk.partial_exits.steps[1].value"]


def test_a_step_must_be_nearer_than_the_target():
    doc = partial_doc([step("rr", "1", "30"), step("rr", "3", "30")])  # the target is 3R
    assert paths(doc) == ["risk.partial_exits.steps[1].value"]
    assert "nearer than the target" in messages(doc)


def test_an_atr_step_needs_an_atr_indicator():
    doc = partial_doc([step("atr", "1", "30")])
    assert paths(doc) == ["risk.partial_exits.steps[0].method"]
    doc["indicators"] = [{"id": "atr14", "type": "ATR", "params": {"period": 14}}]
    assert validate_dsl(doc).valid


def test_an_unknown_step_method_or_key_is_refused():
    assert paths(partial_doc([step("ticks", "1", "30")])) == ["risk.partial_exits.steps[0].method"]
    extra = partial_doc()
    extra["risk"]["partial_exits"]["trail_after"] = True
    assert paths(extra) == ["risk.partial_exits.trail_after"]


def test_a_single_option_strategy_takes_percent_or_rr_steps_only():
    doc = partial_doc([step("points", "10", "50")])
    doc["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "25"}
    assert paths(doc) == ["risk.partial_exits.steps[0].method"]


def test_partial_exits_and_option_legs_cannot_be_combined():
    doc = legs_doc()
    doc["risk"]["partial_exits"] = {"steps": [step("percent", "10", "50")]}
    assert paths(doc) == ["risk.partial_exits"]
    assert "cannot be combined with multi-leg" in messages(doc)


# ---------------------------------------------------------------- bad option legs


def test_two_to_four_legs():
    assert paths(legs_doc([leg("BUY", "CE", "ATM")])) == ["options"]
    five = [leg("BUY", "CE", f"ATM+{n}") for n in range(1, 6)]
    assert paths(legs_doc(five)) == ["options"]


def test_the_single_selector_and_the_legs_cannot_both_be_used():
    doc = legs_doc()
    doc["option"] = {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"}
    assert paths(doc) == ["options"]
    assert "not both" in messages(doc)


def test_a_leg_needs_a_known_action_right_moneyness_and_a_whole_ratio():
    assert paths(legs_doc([leg("HOLD", "CE", "ATM"), VERTICAL[1]])) == ["options[0].action"]
    assert paths(legs_doc([leg("BUY", "XX", "ATM"), VERTICAL[1]])) == ["options[0].right"]
    assert paths(legs_doc([leg("BUY", "CE", "OTM5"), VERTICAL[1]])) == ["options[0]"]
    for ratio in (0, 11, "2", 1.5):
        assert paths(legs_doc([leg("BUY", "CE", "ATM", ratio=ratio), VERTICAL[1]])) == [
            "options[0].ratio"
        ]


def test_all_legs_share_one_expiry_in_this_version():
    doc = legs_doc([leg("BUY", "CE", "ATM"), leg("SELL", "CE", "ATM+2", expiry="NEXT_WEEK")])
    assert paths(doc) == ["options[1].expiry"]


def test_the_same_contract_twice_is_refused():
    doc = legs_doc([leg("BUY", "CE", "ATM"), leg("SELL", "CE", "ATM")])
    assert paths(doc) == ["options[1]"]
    assert "use the ratio" in messages(doc)


def test_multi_leg_stop_and_target_are_percent_or_points_of_net_premium():
    doc = legs_doc()
    doc["indicators"] = [{"id": "atr14", "type": "ATR", "params": {"period": 14}}]
    doc["risk"]["stop_loss"] = {"method": "atr", "value": "2"}
    doc["risk"]["target"] = {"method": "rr", "value": "2"}
    assert paths(doc) == ["risk.stop_loss.method", "risk.target.method"]
    points = legs_doc()
    points["risk"]["stop_loss"] = {"method": "points", "value": "20"}
    points["risk"]["target"] = {"method": "points", "value": "30"}
    assert validate_dsl(points).valid


def test_multi_leg_refuses_a_trailing_stop_and_short_rules():
    doc = legs_doc()
    doc["risk"]["trailing_stop"] = {"enabled": True, "method": "percent", "value": "10"}
    assert paths(doc) == ["risk.trailing_stop.enabled"]
    shorts = legs_doc()
    shorts["short_entry"] = copy.deepcopy(ALWAYS)
    shorts["short_exit"] = copy.deepcopy(ALWAYS)
    assert paths(shorts) == ["short_entry"]


def test_a_percent_stop_above_100_is_still_refused_without_legs():
    doc = base()
    doc["risk"]["stop_loss"] = {"method": "percent", "value": "150"}
    assert paths(doc) == ["risk.stop_loss.value"]
    huge = legs_doc()
    huge["risk"]["stop_loss"] = {"method": "percent", "value": "1001"}
    assert paths(huge) == ["risk.stop_loss.value"]
