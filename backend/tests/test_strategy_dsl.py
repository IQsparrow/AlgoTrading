"""Strategy DSL v1 validation (docs/06): schema, references, limits, risk rules, and float
rejection."""

from __future__ import annotations

import copy

from app.strategies.dsl import StrategyDSL
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl


def _template() -> dict:
    return copy.deepcopy(list_templates()[0]["dsl_json"])


def _paths(raw: dict) -> list[str]:
    return [e.path for e in validate_dsl(raw).errors]


def _messages(raw: dict) -> list[str]:
    return [e.message for e in validate_dsl(raw).errors]


def test_ema_cross_rsi_template_is_valid():
    result = validate_dsl(_template())
    assert result.valid
    assert result.to_dict() == {"valid": True, "errors": []}
    assert isinstance(result.dsl, StrategyDSL)


def test_templates_are_served_as_copies():
    first = list_templates()
    first[0]["dsl_json"]["context"]["timeframe"] = "1d"
    assert list_templates()[0]["dsl_json"]["context"]["timeframe"] == "15m"


def test_unknown_root_key_is_rejected():
    raw = _template()
    raw["unexpected"] = True
    assert not validate_dsl(raw).valid
    assert "unexpected" in _paths(raw)


def test_float_risk_value_is_rejected():
    raw = _template()
    raw["risk"]["stop_loss"]["value"] = 1.5
    assert "risk.stop_loss.value" in _paths(raw)


def test_float_constant_is_rejected():
    raw = _template()
    raw["entry"]["conditions"][1]["right"] = {"const": 50.0}
    result = validate_dsl(raw)
    assert not result.valid
    assert any("right" in p for p in _paths(raw))


def test_unknown_indicator_reference_is_rejected():
    raw = _template()
    raw["entry"]["conditions"][0]["left"] = "ema_missing"
    assert "entry.conditions[0].left" in _paths(raw)


def test_reserved_price_source_id_is_rejected():
    raw = _template()
    raw["indicators"][0]["id"] = "close"
    assert "indicators[0].id" in _paths(raw)


def test_invalid_macd_output_column_is_rejected():
    raw = _template()
    raw["entry"]["conditions"][0]["left"] = "ema_fast.macd"
    assert "entry.conditions[0].left" in _paths(raw)


def test_indicator_period_out_of_range_is_rejected():
    raw = _template()
    raw["indicators"][0]["params"]["period"] = 0
    assert "indicators[0].params" in _paths(raw)


def test_session_start_must_precede_end():
    raw = _template()
    raw["context"]["session_filter"] = {"start": "15:15", "end": "09:15"}
    assert "context.session_filter" in _paths(raw)


def test_unsupported_timeframe_is_rejected():
    raw = _template()
    raw["context"]["timeframe"] = "2m"
    assert "context.timeframe" in _paths(raw)


def test_unsupported_schema_version_is_rejected():
    raw = _template()
    raw["dsl_schema_version"] = "2.0"
    assert "dsl_schema_version" in _paths(raw)


def test_group_nesting_limit_is_enforced():
    raw = _template()
    node: dict = {"type": "compare", "left": "rsi14", "op": ">", "right": {"const": "50"}}
    for _ in range(6):
        node = {"type": "group", "op": "AND", "conditions": [node]}
    raw["entry"] = node
    assert any("nest at most" in m for m in _messages(raw))


def test_constant_against_constant_is_rejected():
    raw = _template()
    raw["entry"]["conditions"][1] = {
        "type": "compare",
        "left": {"const": "1"},
        "op": ">",
        "right": {"const": "2"},
    }
    assert any("reference an indicator or price source" in m for m in _messages(raw))


def test_percent_position_sizing_above_100_is_rejected():
    raw = _template()
    raw["risk"]["position_sizing"]["value"] = "150"
    assert "risk.position_sizing.value" in _paths(raw)


def test_missing_stop_loss_is_rejected():
    raw = _template()
    del raw["risk"]["stop_loss"]
    assert "risk.stop_loss" in _paths(raw)


def test_max_risk_per_trade_cannot_exceed_daily_loss():
    raw = _template()
    raw["risk"]["max_risk_per_trade"] = "5000"
    raw["risk"]["max_daily_loss"] = "1000"
    assert "risk.max_risk_per_trade" in _paths(raw)


def test_enabled_trailing_stop_needs_settings():
    raw = _template()
    raw["risk"]["trailing_stop"] = {"enabled": True}
    assert "risk.trailing_stop" in _paths(raw)


def test_invalid_document_has_no_dsl_object():
    raw = _template()
    raw["risk"]["stop_loss"]["value"] = 1.5
    result = validate_dsl(raw)
    assert result.dsl is None
    assert not result.valid
