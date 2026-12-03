# ruff: noqa: F811 (the fixtures come from test_mt5_orders and test_mt5_bots)
"""Fixes from the code review of MT5 steps 1 to 3 (W-5F), bots: docs/29 section 15."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.errors import ValidationError
from app.db.models import Mt5Approval, Mt5Connection, Mt5Decision, Mt5Deployment
from app.mt5 import bots
from app.mt5 import engine as bot_engine
from app.mt5 import orders as order_flow
from tests.test_mt5_bots import (  # noqa: F401
    SIGNAL,
    _bar_at,
    _bot_orders,
    _carry,
    _close_bar,
    _create,
    _decisions,
    _dep,
    _env,
    _running,
    clock,
    switches,
)
from tests.test_mt5_orders import API, MONDAY_NOON, switch_on  # noqa: F401


def _approve(client, headers, approval_id):
    return client.post(f"{API}/approvals/{approval_id}/approve", headers=headers)


def _waiting(client, headers):
    return client.get(f"{API}/approvals", headers=headers).json()["items"]


# ------------------------------------------------------------------ 9. approvals re-run the limits


def test_an_approval_is_refused_when_the_bots_trades_per_day_ran_out_meanwhile(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(
        client,
        auth_headers,
        db,
        user,
        clock,
        mode="approval",
        max_open_positions=2,
        max_trades_per_day=1,
    )
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (first,) = _waiting(client, auth_headers)
    # A second request waiting at the same time (the first one's plan again, on the same bar).
    again = db.get(Mt5Approval, first["id"])
    db.add(
        Mt5Approval(
            connection_id=again.connection_id,
            deployment_id=dep_id,
            decision_id=again.decision_id,
            action="enter",
            plan_json=again.plan_json,
            status="waiting",
            created_at=clock.now,
            expires_at=again.expires_at,
        )
    )
    db.commit()
    second = next(a for a in _waiting(client, auth_headers) if a["id"] != first["id"])
    clock.advance(seconds=5)
    bridge.tick("EURUSD.m", "1.08012", "1.08020")
    bridge.cycle()
    assert _approve(client, auth_headers, first["id"]).json()["order"]["status"] == "queued"
    refused = _approve(client, auth_headers, second["id"])
    assert refused.status_code == 200 and refused.json()["order"] is None
    assert "1 trades today; the limit is 1" in refused.json()["note"]
    assert refused.json()["approval"]["status"] == "refused"
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1
    kinds = [e["kind"] for e in _dep(client, auth_headers, base, dep_id)["events"]]
    assert "approval_refused" in kinds


def test_an_approval_re_reads_the_status_of_the_bot_after_the_claim(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    approval = db.get(Mt5Approval, _waiting(client, auth_headers)[0]["id"])
    dep = db.get(Mt5Deployment, dep_id)
    row = db.get(Mt5Connection, dep.connection_id)
    approval.status = "approved"  # as it is when the claim has been made
    db.flush()
    dep.status = "paused"
    assert bot_engine._approval_refusal(db, row, dep, approval, clock.now) == "the bot is paused"
    dep.status = "running"
    assert bot_engine._approval_refusal(db, row, dep, approval, clock.now) is None


def test_an_approval_that_fails_after_the_claim_refuses_cleanly_and_says_why(
    client, auth_headers, db, user, clock, switches, monkeypatch
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (waiting,) = _waiting(client, auth_headers)

    def boom(*_args):
        raise ZeroDivisionError("division by zero")

    monkeypatch.setattr(bot_engine, "_place_approved", boom)
    answer = _approve(client, auth_headers, waiting["id"])
    assert answer.status_code == 200, answer.text  # not a 500, and the claim is not left hanging
    assert answer.json()["order"] is None and "ZeroDivisionError" in answer.json()["note"]
    assert answer.json()["approval"]["status"] == "refused"
    assert _bot_orders(client, auth_headers, base, dep_id) == []


# ------------------------------------------------------------------ 10. a closing result is awaited


def test_a_bot_with_a_daily_loss_limit_waits_while_a_closing_deal_is_missing(
    client, auth_headers, db, user, clock, switches, monkeypatch
):
    monkeypatch.setattr(bot_engine, "DEALS_WAIT", timedelta(minutes=10))
    bridge, base, dep_id, _ = _running(
        client, auth_headers, db, user, clock, daily_loss_limit="50.00"
    )
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    ticket = _dep(client, auth_headers, base, dep_id)["open_positions"][0]["ticket"]
    bridge.stop_hit(ticket, "1.07911")
    late = bridge.deals.pop()  # the position left the list; its closing deal has not arrived
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    _close_bar(bridge, clock, _bar_at(1), SIGNAL)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked"
    assert "waiting for the closing result" in newest["reason"]
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1

    bridge.deals.append(late)  # the deal arrives: the loss is known and the bot may enter again
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    _close_bar(bridge, clock, _bar_at(2), SIGNAL)
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "enter_long"


def test_a_bot_without_a_loss_limit_is_not_held_up_by_a_missing_closing_deal(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    ticket = _dep(client, auth_headers, base, dep_id)["open_positions"][0]["ticket"]
    bridge.stop_hit(ticket, "1.07911")
    bridge.deals.pop()
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    _close_bar(bridge, clock, _bar_at(1), SIGNAL)
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "enter_long"


# ------------------------------------------------------------------ 11. sizing


def _symbol(**over):
    base = dict(
        tick_size=Decimal("0.00001"),
        point=Decimal("0.00001"),
        tick_value=Decimal("1"),
        volume_min=Decimal("0.01"),
        volume_max=Decimal("100"),
        volume_step=Decimal("0.01"),
    )
    return SimpleNamespace(**{**base, **over})


def _bot(**over):
    return SimpleNamespace(sizing_method="risk_percent", sizing_value=Decimal("1"), **over)


def test_risk_sizing_with_a_zero_tick_size_falls_back_to_the_point(db):
    dsl = SimpleNamespace(risk=SimpleNamespace(max_risk_per_trade=None))
    lots = bots.lots_for(
        _bot(), dsl, _symbol(tick_size=Decimal("0")), Decimal("10000"), Decimal("0.0010")
    )
    assert lots == Decimal("1.00")  # 100 ticks of 1.00 per lot: 100 at risk buys 1 lot
    refused = bots.lots_for(
        _bot(),
        dsl,
        _symbol(tick_size=Decimal("0"), point=Decimal("0")),
        Decimal("10000"),
        Decimal("0.0010"),
    )
    assert isinstance(refused, str) and "not usable" in refused
    stepless = bots.lots_for(
        _bot(), dsl, _symbol(volume_step=Decimal("0")), Decimal("10000"), Decimal("0.0010")
    )
    assert isinstance(stepless, str)


# ------------------------------------------------------------------ 12. netting accounts


def test_on_a_netting_account_a_paused_bot_that_holds_a_position_keeps_the_symbol(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, first_id, version = _running(client, auth_headers, db, user, clock)
    bridge.margin_mode = "netting"
    bridge.cycle()
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, first_id)["open_positions"]
    assert (
        client.post(f"{base}/deployments/{first_id}/pause", headers=auth_headers).status_code == 200
    )
    second = _create(client, auth_headers, base, version, label="second")
    assert second.status_code == 201, second.text
    blocked = client.post(f"{base}/deployments/{second.json()['id']}/start", headers=auth_headers)
    assert blocked.status_code == 409 and "still holds a position" in blocked.text
    # Once the first bot is flat, the symbol is free again.
    bridge.positions = []
    bridge.cycle()
    assert (
        client.post(f"{base}/deployments/{first_id}/stop", headers=auth_headers).status_code == 200
    )
    bridge.cycle()
    ok = client.post(f"{base}/deployments/{second.json()['id']}/start", headers=auth_headers)
    assert ok.status_code == 200, ok.text


def test_the_start_checks_run_under_the_connection_lock(
    client, auth_headers, db, user, clock, switches, monkeypatch
):
    bridge, base, dep_id, _ = _env(client, auth_headers, db, user, clock)
    held = []
    real = order_flow.connection_lock

    class Spy:
        def __init__(self, db, row):
            self.inner = real(db, row)

        def __enter__(self):
            held.append(True)
            return self.inner.__enter__()

        def __exit__(self, *args):
            held.pop()
            return self.inner.__exit__(*args)

    monkeypatch.setattr(order_flow, "connection_lock", Spy)
    seen = []
    original = bots._start_locked

    def watch(*args):
        seen.append(bool(held))
        return original(*args)

    monkeypatch.setattr(bots, "_start_locked", watch)
    assert (
        client.post(f"{base}/deployments/{dep_id}/start", headers=auth_headers).status_code == 200
    )
    assert seen == [True]


# ------------------------------------------------------------------ 13. recovery and decisions


def test_recover_closes_decisions_left_evaluating_as_interrupted(
    client, auth_headers, db, user, clock, switches, session_factory
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    stale = Mt5Decision(
        deployment_id=dep_id,
        bar_ts=_bar_at(0),
        received_at=clock.now,
        outcome="evaluating",
        reason="",
        values_json={},
    )
    db.add(stale)
    db.commit()
    assert bot_engine.recover(session_factory, clock.now) == 1
    db.refresh(stale)
    assert stale.outcome == "interrupted" and "stopped while this bar" in stale.reason
    shown = _decisions(client, auth_headers, base, dep_id)
    assert [d["outcome"] for d in shown] == ["interrupted"]


def test_an_approval_links_to_its_own_decision_not_to_any_evaluating_row(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    old = Mt5Decision(
        deployment_id=dep_id,
        bar_ts=_bar_at(-3),
        received_at=clock.now,
        outcome="evaluating",
        reason="",
        values_json={},
    )
    db.add(old)
    db.commit()
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (waiting,) = _waiting(client, auth_headers)
    approval = db.get(Mt5Approval, waiting["id"])
    own = next(d for d in _decisions(client, auth_headers, base, dep_id) if d["approval_id"])
    assert approval.decision_id == own["id"] != old.id
    assert own["outcome"] == "enter_long"


# ------------------------------------------------------------------ 14. live bars on the grid


def test_a_live_bar_off_the_timeframes_grid_is_refused(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    clock.now = _bar_at(0) + timedelta(minutes=6)
    bridge.tick("EURUSD.m", "1.08012", "1.08020")
    bridge.cycle()
    off = bridge.closed_bar("EURUSD.m", "M5", int(_bar_at(0).timestamp()) + 30, "1.10000")
    refused = bridge.send_bars("EURUSD.m", "M5", [off])
    assert refused.status_code == 422 and "grid" in refused.json()["error"]["message"]
    assert _decisions(client, auth_headers, base, dep_id) == []
    on = bridge.closed_bar("EURUSD.m", "M5", int(_bar_at(0).timestamp()), "1.10000")
    assert bridge.send_bars("EURUSD.m", "M5", [on]).status_code == 200


def test_the_grid_is_the_brokers_in_server_time(db):
    from app.mt5 import bars

    sym = SimpleNamespace(active=True)
    # H4 bars open at 00:00, 04:00 ... server time; with a +2 h offset that is 22:00, 02:00 ... UTC.
    ok = {
        "time": 22 * 3600,
        "open": "1",
        "high": "1",
        "low": "1",
        "close": "1",
        "tick_volume": 1,
        "spread": 1,
    }
    now = MONDAY_NOON + timedelta(days=2)
    assert bars.check_live(sym, "H4", [ok], now, 7200)[0].time == 22 * 3600
    with pytest.raises(ValidationError, match="grid"):
        bars.check_live(sym, "H4", [ok], now, 0)
