"""Per-trade loss limit (D100) and the manual-signals template."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from app.paper.engine import Block, EngineState, Fill, advance
from app.paper.risk import RULE_MAX_TRADE_LOSS, check_entry
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl
from tests.test_paper_api import (
    PAPER,
    _account,
    _deploy,
    _dsl,
    _get,
    _insert,
    _market,
    _step,
    _version,
)
from tests.test_paper_engine import CAPITAL, OPEN, config, make_dsl, market


def test_check_entry_compares_the_planned_loss_with_the_limit():
    limited = replace(OPEN, max_trade_loss=Decimal("100"))
    assert check_entry(limited, 10, Decimal("1000"), planned_loss=Decimal("100")) is None
    verdict = check_entry(limited, 10, Decimal("1000"), planned_loss=Decimal("100.01"))
    assert verdict is not None and verdict.rule == RULE_MAX_TRADE_LOSS
    assert "100.01" in verdict.reason and "100" in verdict.reason
    no_limit = check_entry(OPEN, 10, Decimal("1000"), planned_loss=Decimal("999999"))
    assert no_limit is None
    assert check_entry(limited, 10, Decimal("1000")) is None  # nothing planned, nothing to judge


def test_the_engine_blocks_an_entry_whose_stop_would_lose_too_much():
    """10 shares near 100 with a 1.5% stop plan a loss of about 15."""
    bars = market()
    strategy = make_dsl()
    tight = replace(OPEN, max_trade_loss=Decimal("10"))
    blocked = advance(strategy, bars, EngineState(), config(), tight, CAPITAL, bars[0].ts)
    assert not [e for e in blocked.events if isinstance(e, Fill)]
    blocks = [e for e in blocked.events if isinstance(e, Block) and e.rule == RULE_MAX_TRADE_LOSS]
    assert blocks and "per-trade limit of 10" in blocks[0].reason

    roomy = replace(OPEN, max_trade_loss=Decimal("20"))
    allowed = advance(strategy, bars, EngineState(), config(), roomy, CAPITAL, bars[0].ts)
    assert [e for e in allowed.events if isinstance(e, Fill)]


def test_a_new_account_has_no_per_trade_limit_until_one_is_set(
    client, auth_headers, instrument, db
):
    _insert(db, instrument, _market())
    account_id = _account(client, auth_headers)
    view = _get(client, auth_headers, f"/accounts/{account_id}")
    assert view["risk_profile"]["max_trade_loss"] == "0.000000"

    body = {
        "expected_version": view["risk_profile"]["version"],
        "max_order_qty": view["risk_profile"]["max_order_qty"],
        "max_notional": view["risk_profile"]["max_notional"],
        "max_open_positions": view["risk_profile"]["max_open_positions"],
        "max_trade_loss": "5",
    }
    updated = client.patch(
        f"{PAPER}/accounts/{account_id}/risk-profile", json=body, headers=auth_headers
    )
    assert updated.status_code == 200, updated.text
    assert Decimal(updated.json()["risk_profile"]["max_trade_loss"]) == Decimal("5")

    version_id = _version(client, auth_headers, _dsl())
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    _step(client, auth_headers, dep["id"])
    orders = _get(client, auth_headers, f"/accounts/{account_id}/orders")
    assert all(o["status"] != "FILLED" for o in orders)
    events = _get(client, auth_headers, f"/accounts/{account_id}/risk-events")
    assert any(e["rule"] == RULE_MAX_TRADE_LOSS for e in events)
    assert any(e["rule"] == "RISK_PROFILE" and "max_trade_loss" in e["reason"] for e in events)


def test_leaving_the_loss_limits_out_keeps_them(client, auth_headers):
    account_id = _account(client, auth_headers)
    profile = _get(client, auth_headers, f"/accounts/{account_id}")["risk_profile"]
    body = {
        "expected_version": profile["version"],
        "max_order_qty": 500,
        "max_notional": profile["max_notional"],
        "max_open_positions": profile["max_open_positions"],
    }
    updated = client.patch(
        f"{PAPER}/accounts/{account_id}/risk-profile", json=body, headers=auth_headers
    ).json()["risk_profile"]
    assert updated["max_order_qty"] == 500
    assert updated["max_daily_loss"] == profile["max_daily_loss"]
    assert Decimal(updated["max_trade_loss"]) == Decimal("0")
    bad = client.patch(
        f"{PAPER}/accounts/{account_id}/risk-profile",
        json={**body, "expected_version": updated["version"], "max_trade_loss": "-1"},
        headers=auth_headers,
    )
    assert bad.status_code == 422


def test_the_manual_signals_template_is_valid_and_never_fires_on_its_own():
    template = next(t for t in list_templates() if t["id"] == "manual_signals")
    result = validate_dsl(template["dsl_json"])
    assert result.valid and result.dsl is not None
    assert result.dsl.context.exit_time == "15:15"
    assert result.dsl.risk.trailing_stop.enabled is True
    strategy = result.dsl.model_copy(
        update={"context": result.dsl.context.model_copy(update={"timeframe": "15m"})}
    )
    run = advance(strategy, market(), EngineState(), config(), OPEN, CAPITAL, market()[0].ts)
    assert run.events == []  # its rules never enter: only an outside signal can
