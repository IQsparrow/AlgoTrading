"""MT5 bridge, step 3 (docs/29 section 13): strategy bots on a demo account.

The stand-in bridge (mt5_fake_bridge.py) sends the live closed bars and carries the orders out.
Time is frozen on a Monday at noon UTC. The bot trades EURUSD.m on M5 with a rule that reads only
the close, so each test chooses the signal by the close of the bar it sends."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.models import (
    Mt5Connection,
    Mt5Decision,
    Mt5Deployment,
    Mt5Order,
    Mt5Symbol,
    Strategy,
    StrategyVersion,
)
from app.mt5 import bots
from app.mt5 import engine as bot_engine
from app.mt5 import orders as order_flow
from tests.mt5_fake_bridge import position
from tests.test_mt5_orders import API, MONDAY_NOON, Clock, _other_user, _ready, _risk

ENTRY_ABOVE = "1.1050"
SIGNAL = "1.10600"  # a bid close that satisfies the entry rule (mid is a little higher)
QUIET = "1.10000"
DOWN = "1.09200"  # satisfies the exit rule of the default strategy (below 1.0950)
DEEP = "1.08800"  # below 1.0900 as well


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    for target in ("app.api.mt5.now_utc", "app.mt5.orders.now_utc", "app.mt5.service.now_utc"):
        monkeypatch.setattr(target, c)
    monkeypatch.setattr("app.mt5.service.MIN_INTERVAL", timedelta(0))
    return c


@pytest.fixture
def switches(monkeypatch):
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)
    monkeypatch.setattr(get_settings(), "mt5_bots_enabled", True)


def _dsl(entry_above=ENTRY_ABOVE, exit_below="1.0950", version="1.0", context=None, **risk):
    return {
        "dsl_schema_version": version,
        "meta": {"name": "Test bot"},
        "context": {"timeframe": "5m", **(context or {})},
        "indicators": [],
        "entry": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": ">", "right": {"const": entry_above}}
            ],
        },
        "exit": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": "<", "right": {"const": exit_below}}
            ],
        },
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "1"},
            "stop_loss": {"method": "percent", "value": "0.1"},
            "target": {"method": "rr", "value": "2"},
            "trailing_stop": {"enabled": False},
            **risk,
        },
    }


def _version(db, user, dsl=None) -> str:
    strategy = Strategy(user_id=user.id, name="Test bot")
    db.add(strategy)
    db.flush()
    doc = dsl or _dsl()
    version = StrategyVersion(
        strategy_id=strategy.id,
        version_int=1,
        dsl_json=doc,
        dsl_schema_version=doc["dsl_schema_version"],
    )
    db.add(version)
    db.commit()
    return version.id


def _body(version_id, **over) -> dict[str, Any]:
    body: dict[str, Any] = {
        "strategy_version_id": version_id,
        "symbol": "EURUSD.m",
        "timeframe": "M5",
        "sizing": {"method": "fixed_lots", "value": "0.01"},
        "mode": "auto",
    }
    body.update(over)
    return body


def _create(client, headers, base, version_id, **over):
    return client.post(f"{base}/deployments", json=_body(version_id, **over), headers=headers)


def _start(client, headers, base, bridge, clock, dep_id):
    """Start the bot and let the bridge answer the history request, as it does on its timer."""
    answered = client.post(f"{base}/deployments/{dep_id}/start", headers=headers)
    assert answered.status_code == 200, answered.text
    bridge.bars_now = int(clock.now.timestamp())
    bridge.cycle()
    bridge.cycle()
    shown = _dep(client, headers, base, dep_id)
    assert shown["status"] == "running", shown["status_note"]
    return shown


def _dep(client, headers, base, dep_id):
    got = client.get(f"{base}/deployments/{dep_id}", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()


def _decisions(client, headers, base, dep_id):
    got = client.get(f"{base}/deployments/{dep_id}/decisions", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()["items"]


def _bot_orders(client, headers, base, dep_id):
    got = client.get(f"{base}/deployments/{dep_id}/orders", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()["items"]


def _env(client, auth_headers, db, user, clock, **over):
    bridge, base = _ready(client, auth_headers)
    bridge.now_ms = lambda: int(clock.now.timestamp() * 1000)
    version_id = _version(db, user, over.pop("dsl", None))
    made = _create(client, auth_headers, base, version_id, **over)
    assert made.status_code == 201, made.text
    return bridge, base, made.json()["id"], version_id


def _running(client, auth_headers, db, user, clock, **over):
    bridge, base, dep_id, version_id = _env(client, auth_headers, db, user, clock, **over)
    _start(client, auth_headers, base, bridge, clock, dep_id)
    return bridge, base, dep_id, version_id


def _close_bar(bridge, clock, opened: datetime, close=QUIET, *, late=2, name="EURUSD.m"):
    """A bar opening at `opened` closes five minutes later; it reaches the app `late` seconds
    after that, with a check-in and a price just before it, as the real bridge sends them."""
    clock.now = opened + timedelta(minutes=5, seconds=late)
    bridge.tick(name, "1.08012", "1.08020")
    bridge.cycle()
    bar = bridge.closed_bar(name, "M5", int(opened.timestamp()), close)
    return bridge.send_bars(name, "M5", [bar])


def _carry(clock, bridge):
    clock.advance(milliseconds=250)
    bridge.cycle()
    bridge.cycle()


def _bar_at(n: int) -> datetime:
    """The n-th bar after the start: the first opens at 12:00."""
    return MONDAY_NOON + timedelta(minutes=5 * n)


# ------------------------------------------------------------------ one decision per bar


def test_each_closed_bar_gets_one_decision_and_a_repeat_changes_nothing(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    sent = _close_bar(bridge, clock, _bar_at(0), QUIET)
    assert sent.status_code == 200 and sent.json()["stored"] == 1
    again = bridge.send_bars(
        "EURUSD.m", "M5", [bridge.closed_bar("EURUSD.m", "M5", int(_bar_at(0).timestamp()), QUIET)]
    )
    assert again.json() == {"ok": True, "stored": 0, "duplicates": 1}
    decisions = _decisions(client, auth_headers, base, dep_id)
    assert len(decisions) == 1
    assert decisions[0]["outcome"] == "none" and decisions[0]["reason"] == "no entry or exit signal"
    assert decisions[0]["bar_time"].startswith("2026-12-07T12:00")
    assert decisions[0]["values"]["rules"] == {
        "long_entry": False,
        "short_entry": False,
        "long_exit": False,
        "short_exit": False,
    }
    assert Decimal(decisions[0]["values"]["close"]) > Decimal("1.1")


def test_the_unique_key_stops_two_decisions_for_one_bar(db, user):
    version_id = _version(db, user)
    conn = Mt5Connection(user_id=user.id, label="x", token_hash="h" * 64)
    db.add(conn)
    db.commit()
    dep = Mt5Deployment(
        connection_id=conn.id,
        strategy_version_id=version_id,
        symbol="EURUSD.m",
        timeframe="M5",
        sizing_method="fixed_lots",
        sizing_value=Decimal("0.01"),
        bars_needed=100,
    )
    db.add(dep)
    db.commit()
    stamp = MONDAY_NOON
    for _ in range(2):
        db.add(Mt5Decision(deployment_id=dep.id, bar_ts=stamp, received_at=stamp, outcome="none"))
        if _:
            with pytest.raises(IntegrityError):
                db.commit()
        else:
            db.commit()


def test_the_reply_asks_for_bars_of_running_bots_only(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _env(client, auth_headers, db, user, clock)
    assert bridge.check_in().json()["want"]["bars"] == []
    _start(client, auth_headers, base, bridge, clock, dep_id)
    (series,) = bridge.check_in().json()["want"]["bars"]
    assert (series["symbol"], series["timeframe"]) == ("EURUSD.m", "M5")
    # the newest bar the app holds, for a bridge that restarted: it carries on from there
    assert isinstance(series["last"], int) and series["last"] % 300 == 0
    assert series["last"] <= int(clock.now.timestamp())
    client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    assert bridge.check_in().json()["want"]["bars"] == []


def test_a_forming_bar_a_bad_token_and_too_many_bars_are_refused(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    clock.now = MONDAY_NOON + timedelta(minutes=3)
    forming = bridge.closed_bar("EURUSD.m", "M5", int(MONDAY_NOON.timestamp()), QUIET)
    refused = bridge.send_bars("EURUSD.m", "M5", [forming])
    assert refused.status_code == 422 and "still forming" in refused.json()["error"]["message"]
    bad = client.post(
        f"{API}/bridge/bars",
        json={"token": "x" * 30, "symbol": "EURUSD.m", "timeframe": "M5", "bars": [forming]},
    )
    assert bad.status_code == 401
    many = bridge.send_bars("EURUSD.m", "M5", [forming] * 11)
    assert many.status_code == 422
    assert bridge.send_bars("NOPE", "M5", [forming]).status_code == 422
    assert _decisions(client, auth_headers, base, dep_id) == []


# ------------------------------------------------------------------ late bars and gaps


def test_a_late_bar_is_recorded_and_nothing_is_sent(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    sent = _close_bar(bridge, clock, _bar_at(0), SIGNAL, late=60)  # the M5 window is 50 s
    assert sent.status_code == 200
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["outcome"] == "late" and decision["reason"].startswith("late, no action")
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    assert bots.late_window("M1") == timedelta(seconds=10)


def test_a_gap_pauses_entries_until_history_fills_it(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    _close_bar(bridge, clock, _bar_at(2), SIGNAL)  # the 12:05 bar never arrived
    shown = _dep(client, auth_headers, base, dep_id)
    assert shown["gap"]["from"].startswith("2026-12-07T12:05")
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "gap" and _bot_orders(client, auth_headers, base, dep_id) == []

    bridge.bars_now = int(clock.now.timestamp())
    bridge.cycle()  # the reply asks for the missing range and the bridge sends it
    bridge.cycle()  # the next check-in sees it done
    assert _dep(client, auth_headers, base, dep_id)["gap"] is None
    kinds = [e["kind"] for e in _dep(client, auth_headers, base, dep_id)["events"]]
    assert "gap" in kinds and "gap_filled" in kinds

    sent = _close_bar(bridge, clock, _bar_at(3), SIGNAL)
    assert sent.status_code == 200
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1


def test_a_weekend_is_not_a_gap(client, auth_headers, db, user, clock, switches):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    sym = db.scalar(select(Mt5Symbol).where(Mt5Symbol.name == "EURUSD.m"))
    from app.mt5 import bars

    friday = datetime(2026, 12, 4, 23, 55, tzinfo=UTC)
    monday = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
    assert bars.is_gap(sym, "M5", friday, monday) is False  # the market was closed
    assert bars.is_gap(sym, "M5", monday, monday + timedelta(minutes=20)) is True


# ------------------------------------------------------------------ start and the history it needs


def test_a_bot_does_not_start_without_enough_history(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _env(client, auth_headers, db, user, clock)
    client.post(f"{base}/deployments/{dep_id}/start", headers=auth_headers)
    bridge.bars_now = int((clock.now - timedelta(days=3, hours=12)).timestamp())  # 57 bars only
    bridge.cycle()
    bridge.cycle()
    shown = _dep(client, auth_headers, base, dep_id)
    assert shown["status"] == "error"
    assert shown["status_note"].startswith("not enough history: ")
    assert "100 needed" in shown["status_note"]
    assert bridge.check_in().json()["want"]["bars"] == []


def test_the_history_needed_grows_with_the_longest_indicator(
    client, auth_headers, db, user, clock, switches
):
    dsl = _dsl()
    dsl["indicators"] = [{"id": "slow", "type": "EMA", "params": {"period": 60}}]
    bridge, base, dep_id, version_id = _env(client, auth_headers, db, user, clock, dsl=dsl)
    assert _dep(client, auth_headers, base, dep_id)["bars_needed"] == 3 * 60 + 50
    seen = client.post(
        f"{base}/deployments/preview", json=_body(version_id), headers=auth_headers
    ).json()
    assert seen["ok"] and seen["bars_needed"] == 230
    assert {"server_switch", "bots_switch", "account_demo", "kill_switch"} <= {
        c["name"] for c in seen["checks"]
    }


def test_bots_need_both_server_switches_and_a_demo_account(
    client, auth_headers, db, user, clock, monkeypatch
):
    bridge, base, dep_id, version_id = _env(client, auth_headers, db, user, clock)
    off = client.post(f"{base}/deployments/{dep_id}/start", headers=auth_headers)
    assert off.status_code == 409 and off.json()["error"]["code"] == "MT5_BOTS_DISABLED"
    monkeypatch.setattr(get_settings(), "mt5_bots_enabled", True)
    still = client.post(f"{base}/deployments/{dep_id}/start", headers=auth_headers)
    assert still.status_code == 409 and "MT5_ORDERS_ENABLED" in still.json()["error"]["message"]

    other_bridge, other_base = _ready(client, auth_headers, trade_mode="contest", label="real")
    refused = _create(client, auth_headers, other_base, version_id)
    assert refused.status_code == 409 and "demo" in refused.json()["error"]["message"]


def test_a_bot_order_is_refused_by_the_order_function_when_the_bots_switch_is_off(
    client, auth_headers, db, user, clock, monkeypatch
):
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)
    bridge, base = _ready(client, auth_headers)
    row = db.scalar(select(Mt5Connection))
    order = order_flow.place(
        db,
        row,
        order_flow.OrderRequest(
            action="market",
            symbol="EURUSD.m",
            side="buy",
            volume=Decimal("0.01"),
            sl=Decimal("1.07900"),
        ),
        clock.now,
        "bot:abc",
    )
    assert order.status == "rejected" and order.reason.startswith("bots_switch:")
    assert order.source == "bot:abc"


def test_features_that_run_in_the_backtest_only_stay_refused(
    client, auth_headers, db, user, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    doc = _dsl(version="1.5")
    doc["risk"]["partial_exits"] = {
        "steps": [{"method": "rr", "value": "1", "close_percent": "50"}]
    }
    refused = _create(client, auth_headers, base, _version(db, user, doc))
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "BACKTEST_ONLY_FEATURE"
    trailing = _dsl(trailing_stop={"enabled": True, "method": "percent", "value": "1"})
    assert _create(client, auth_headers, base, _version(db, user, trailing)).status_code == 422


def test_a_margin_mode_the_app_does_not_know_is_refused(client, auth_headers, clock, switches):
    bridge, base = _ready(client, auth_headers)
    body = bridge.body()
    body["account"]["margin_mode"] = "weird"
    assert client.post(f"{API}/bridge/check-in", json=body).status_code == 422


def test_the_netting_rule_and_the_ten_bot_limit(client, auth_headers, db, user, clock, switches):
    bridge, base, first, version_id = _running(client, auth_headers, db, user, clock)
    second = _create(client, auth_headers, base, version_id).json()["id"]

    bridge.margin_mode = "netting"
    bridge.cycle()
    clash = client.post(f"{base}/deployments/{second}/start", headers=auth_headers)
    assert clash.status_code == 409 and "only one bot may run on EURUSD.m" in clash.text

    bridge.margin_mode = "hedging"
    bridge.cycle()
    assert (
        client.post(f"{base}/deployments/{second}/start", headers=auth_headers).status_code == 200
    )
    bridge.bars_now = int(clock.now.timestamp())
    bridge.cycle()
    bridge.cycle()
    assert _dep(client, auth_headers, base, second)["status"] == "running"

    bridge.margin_mode = None
    bridge.cycle()
    third = _create(client, auth_headers, base, version_id).json()["id"]
    unknown = client.post(f"{base}/deployments/{third}/start", headers=auth_headers)
    assert unknown.status_code == 409 and "margin mode" in unknown.json()["error"]["message"]

    bridge.margin_mode = "hedging"
    bridge.cycle()
    for dep in db.scalars(select(Mt5Deployment).where(Mt5Deployment.id != third)):
        dep.status = "running"
    extra = [
        Mt5Deployment(
            connection_id=dep.connection_id,
            strategy_version_id=version_id,
            symbol="EURUSD.m",
            timeframe="M5",
            sizing_method="fixed_lots",
            sizing_value=Decimal("0.01"),
            status="running",
            bars_needed=100,
        )
        for _ in range(8)
    ]
    db.add_all(extra)
    db.commit()
    full = client.post(f"{base}/deployments/{third}/start", headers=auth_headers)
    assert full.status_code == 409 and "at most 10 bots" in full.json()["error"]["message"]


# ------------------------------------------------------------------ entries


def test_an_auto_bot_sends_an_entry_with_its_stop_and_target_through_the_order_function(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    sent = _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    assert sent.status_code == 200
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["outcome"] == "enter_long" and decision["order_id"]
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["source"] == f"bot:{dep_id}" and order["id"] == decision["order_id"]
    assert order["status"] == "queued" and order["volume"] == "0.01"
    assert (
        order["sl"] == "1.07911" and order["tp"] == "1.08238"
    )  # 0.1% of the ask, rounded away; 2R
    assert {c["name"] for c in order["checks"]} >= {"bots_switch", "stop_required", "kill_switch"}
    assert decision["values"]["rules"]["long_entry"] is True

    _carry(clock, bridge)
    done = client.get(f"{base}/orders/{order['id']}", headers=auth_headers).json()
    assert done["status"] == "done" and done["took_ms"] is not None
    shown = _dep(client, auth_headers, base, dep_id)
    assert [p["side"] for p in shown["open_positions"]] == ["buy"]
    assert shown["open_positions"][0]["sl"] == "1.07911"


def test_sizing_by_risk_uses_the_tick_value_with_decimals(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(
        client,
        auth_headers,
        db,
        user,
        clock,
        sizing={"method": "risk_percent", "value": "0.1"},
    )
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    # 0.1% of 10000 = 10.00; a stop 0.00109 away is 109 ticks of 1.00 each: 10 / 109 = 0.0917
    assert order["volume"] == "0.09" and order["status"] == "queued"


def test_risk_sizing_rounds_down_and_refuses_below_the_minimum_lot(db, user):
    sym = Mt5Symbol(
        name="EURUSD.m",
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("1"),
        volume_min=Decimal("0.01"),
        volume_max=Decimal("100"),
        volume_step=Decimal("0.01"),
    )
    dep = Mt5Deployment(sizing_method="risk_percent", sizing_value=Decimal("1"))
    dsl = bots.StrategyDSL.model_validate(_dsl())
    lots = bots.lots_for(dep, dsl, sym, Decimal("10000"), Decimal("0.00250"))
    assert lots == Decimal("0.40")  # 100.00 / (250 ticks * 1.00)
    odd = bots.lots_for(dep, dsl, sym, Decimal("10000"), Decimal("0.00300"))
    assert odd == Decimal("0.33")  # 0.3333 rounds down, never up
    small = bots.lots_for(dep, dsl, sym, Decimal("100"), Decimal("0.01000"))
    assert isinstance(small, str) and "minimum lot" in small
    fixed = Mt5Deployment(sizing_method="fixed_lots", sizing_value=Decimal("0.05"))
    assert bots.lots_for(fixed, dsl, sym, Decimal("1"), Decimal("1")) == Decimal("0.05")


def test_a_short_stop_is_rounded_away_and_the_target_toward_the_price():
    sym = Mt5Symbol(tick_size=Decimal("0.00001"), point=Decimal("0.00001"))
    dsl = bots.StrategyDSL.model_validate(_dsl())
    found = bots.levels(dsl, "sell", Decimal("1.08012"), None, sym)
    assert not isinstance(found, str)
    assert found.sl == Decimal("1.08121") and found.tp == Decimal("1.07794")
    assert found.stop_distance == Decimal("0.00109")


def test_a_bot_in_approval_mode_waits_and_the_order_is_made_only_when_approved(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    waiting = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    assert (
        len(waiting) == 1 and waiting[0]["action"] == "enter" and waiting[0]["symbol"] == "EURUSD.m"
    )
    assert 55_000 < waiting[0]["expires_in_ms"] <= 60_000
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert (
        decision["approval_id"] == waiting[0]["id"] and "waiting for approval" in decision["reason"]
    )

    clock.advance(seconds=10)
    bridge.tick("EURUSD.m", "1.08012", "1.08020")
    bridge.cycle()
    done = client.post(f"{API}/approvals/{waiting[0]['id']}/approve", headers=auth_headers)
    assert done.status_code == 200, done.text
    assert done.json()["order"]["status"] == "queued"
    assert done.json()["order"]["source"] == f"bot:{dep_id}"
    again = client.post(f"{API}/approvals/{waiting[0]['id']}/approve", headers=auth_headers)
    assert again.status_code == 409
    assert client.get(f"{API}/approvals", headers=auth_headers).json()["items"] == []
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1


def test_an_approval_left_for_a_minute_is_dropped_and_no_order_is_made(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (waiting,) = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    clock.advance(seconds=61)
    bridge.cycle()
    assert client.get(f"{API}/approvals", headers=auth_headers).json()["items"] == []
    late = client.post(f"{API}/approvals/{waiting['id']}/approve", headers=auth_headers)
    assert late.status_code == 409 and "expired" in late.json()["error"]["message"]
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    kinds = [e["kind"] for e in _dep(client, auth_headers, base, dep_id)["events"]]
    assert "approval_expired" in kinds


def test_an_approval_can_be_rejected_and_belongs_to_its_owner(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (waiting,) = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    stranger = _other_user(db)
    assert client.get(f"{API}/approvals", headers=stranger).json()["items"] == []
    assert (
        client.post(f"{API}/approvals/{waiting['id']}/approve", headers=stranger).status_code == 404
    )
    assert (
        client.post(f"{API}/approvals/{waiting['id']}/reject", headers=stranger).status_code == 404
    )
    gone = client.post(f"{API}/approvals/{waiting['id']}/reject", headers=auth_headers)
    assert gone.status_code == 200 and gone.json()["approval"]["status"] == "rejected"
    assert _bot_orders(client, auth_headers, base, dep_id) == []


# ------------------------------------------------------------------ exits and ownership


def test_a_bot_exits_by_rule_with_a_close_order_for_its_own_position(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    (position_,) = _dep(client, auth_headers, base, dep_id)["open_positions"]
    _close_bar(bridge, clock, _bar_at(1), DOWN)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "exit" and "exit rules satisfied" in newest["reason"]
    closing = [
        o
        for o in _bot_orders(client, auth_headers, base, dep_id)
        if o["action"] == "close_position"
    ]
    assert len(closing) == 1 and closing[0]["position_ticket"] == position_["ticket"]
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, dep_id)["open_positions"] == []
    assert bridge.positions == []


def test_two_bots_on_one_symbol_manage_only_their_own_positions(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, first, version_id = _running(client, auth_headers, db, user, clock)
    other_version = _version(db, user, _dsl(exit_below="1.0900"))
    second = _create(client, auth_headers, base, other_version).json()["id"]
    _start(client, auth_headers, base, bridge, clock, second)
    bridge.positions.append(position(777, "EURUSD.m"))  # opened by hand: nobody's but the owner's
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    mine = {d: _dep(client, auth_headers, base, d)["open_positions"] for d in (first, second)}
    assert len(mine[first]) == 1 and len(mine[second]) == 1
    assert mine[first][0]["ticket"] != mine[second][0]["ticket"]

    _close_bar(bridge, clock, _bar_at(1), DOWN)  # exits the first bot's rule only
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, first)["open_positions"] == []
    assert [p["ticket"] for p in _dep(client, auth_headers, base, second)["open_positions"]] == [
        mine[second][0]["ticket"]
    ]
    assert 777 in [p["ticket"] for p in bridge.positions]

    _close_bar(bridge, clock, _bar_at(2), DEEP)
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, second)["open_positions"] == []
    assert [p["ticket"] for p in bridge.positions] == [777]  # the manual one is still open


def test_the_exit_time_blocks_entries_and_closes_what_the_bot_holds(
    client, auth_headers, db, user, clock, switches
):
    early = _dsl(version="1.3", context={"exit_time": "23:00"})
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, dsl=early)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)  # 17:35 IST: before the exit time
    _carry(clock, bridge)
    assert len(_dep(client, auth_headers, base, dep_id)["open_positions"]) == 1

    late = _dsl(version="1.3", context={"exit_time": "17:00"})
    version_id = _version(db, user, late)
    other = _create(client, auth_headers, base, version_id).json()["id"]
    client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    _start(client, auth_headers, base, bridge, clock, other)
    _close_bar(bridge, clock, _bar_at(1), SIGNAL)  # next bar opens 17:40 IST: past 17:00
    newest = _decisions(client, auth_headers, base, other)[0]
    assert newest["outcome"] == "blocked" and "exit time" in newest["reason"]


# ------------------------------------------------------------------ limits and the kill switch


def test_a_bot_holds_no_more_than_its_own_limit(client, auth_headers, db, user, clock, switches):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    _close_bar(bridge, clock, _bar_at(1), SIGNAL)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked" and "already holds 1 of 1" in newest["reason"]
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1


def test_a_bot_stops_entering_after_its_trades_per_day(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, max_trades_per_day=1)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    _close_bar(bridge, clock, _bar_at(1), DOWN)
    _carry(clock, bridge)
    _close_bar(bridge, clock, _bar_at(2), SIGNAL)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked" and "1 trades today" in newest["reason"]


def test_a_bot_stops_entering_at_its_own_daily_loss_limit(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(
        client, auth_headers, db, user, clock, daily_loss_limit="1.00"
    )
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    _close_bar(bridge, clock, _bar_at(1), DOWN)
    _carry(clock, bridge)  # the trade cost 1.40 in commission: over the 1.00 limit
    _close_bar(bridge, clock, _bar_at(2), SIGNAL)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked" and "daily loss limit" in newest["reason"]


def test_the_account_wide_limits_apply_to_bot_orders_too(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _risk(client, auth_headers, base, max_open_positions=1)
    bridge.positions.append(position(777, "EURUSD.m"))
    bridge.cycle()
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["status"] == "rejected" and order["reason"].startswith("max_open_positions:")
    decision = _decisions(client, auth_headers, base, dep_id)[0]
    assert decision["outcome"] == "enter_long" and "order refused" in decision["reason"]
    assert bridge.check_in().json()["orders"] == []  # a refused order is never sent


def test_the_kill_switch_stops_entries_but_not_exits(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    _risk(client, auth_headers, base, kill_switch=True)
    _close_bar(bridge, clock, _bar_at(1), DOWN)
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "exit"
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, dep_id)["open_positions"] == []
    _close_bar(bridge, clock, _bar_at(2), SIGNAL)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked" and "kill switch" in newest["reason"]
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 2  # the entry and the exit


# ------------------------------------------------------------------ restart, stop, broker close


def test_a_restart_does_not_enter_a_second_time(
    client, auth_headers, db, user, clock, switches, session_factory
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    assert bot_engine.recover(session_factory, clock.now) == 1
    repeat = bridge.send_bars(
        "EURUSD.m", "M5", [bridge.closed_bar("EURUSD.m", "M5", int(_bar_at(0).timestamp()), SIGNAL)]
    )
    assert repeat.status_code == 200
    assert len(_decisions(client, auth_headers, base, dep_id)) == 1
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1
    shown = _dep(client, auth_headers, base, dep_id)
    assert len(shown["open_positions"]) == 1 and "restart" in [e["kind"] for e in shown["events"]]
    _close_bar(bridge, clock, _bar_at(1), SIGNAL)  # state came back from the stored rows
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "blocked"


def test_a_position_closed_at_the_broker_is_noticed_and_recorded_with_its_result(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    ticket = _dep(client, auth_headers, base, dep_id)["open_positions"][0]["ticket"]
    bridge.stop_hit(ticket, "1.07911")
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    shown = _dep(client, auth_headers, base, dep_id)
    assert shown["open_positions"] == []
    closed = [e for e in shown["events"] if e["kind"] == "closed"]
    assert len(closed) == 1 and "stop loss hit at 1.07911" in closed[0]["text"]
    assert "result -6.40 USD" in closed[0]["text"]  # -5.00 profit, -0.70 commission in and out
    bridge.cycle()
    assert (
        len(
            [e for e in _dep(client, auth_headers, base, dep_id)["events"] if e["kind"] == "closed"]
        )
        == 1
    )


def test_a_vanished_position_waits_for_a_closing_deal_that_is_late(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    ticket = _dep(client, auth_headers, base, dep_id)["open_positions"][0]["ticket"]
    bridge.stop_hit(ticket, "1.07911")
    late = bridge.deals.pop()  # the bridge's deal count has not caught up with the close yet
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    kinds = [e["kind"] for e in _dep(client, auth_headers, base, dep_id)["events"]]
    assert "closed" not in kinds

    bridge.deals.append(late)
    clock.advance(seconds=3)
    bridge.cycle()
    bridge.cycle()
    closed = [
        e for e in _dep(client, auth_headers, base, dep_id)["events"] if e["kind"] == "closed"
    ]
    assert len(closed) == 1 and "stop loss hit at 1.07911" in closed[0]["text"]


def test_a_position_with_no_closing_deal_after_two_minutes_is_recorded_as_such(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    ticket = _dep(client, auth_headers, base, dep_id)["open_positions"][0]["ticket"]
    bridge.stop_hit(ticket, "1.07911")
    bridge.deals.pop()
    clock.advance(seconds=30)  # long after the fill: the wait runs from when it vanished
    bridge.cycle()
    bridge.cycle()
    assert "closed" not in [e["kind"] for e in _dep(client, auth_headers, base, dep_id)["events"]]
    clock.advance(seconds=130)
    bridge.cycle()
    bridge.cycle()
    closed = [
        e for e in _dep(client, auth_headers, base, dep_id)["events"] if e["kind"] == "closed"
    ]
    assert len(closed) == 1 and "no closing deal was found" in closed[0]["text"]


def test_pause_keeps_positions_and_start_resumes_after_loading_history_again(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, mode="approval")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    assert len(client.get(f"{API}/approvals", headers=auth_headers).json()["items"]) == 1
    paused = client.post(f"{base}/deployments/{dep_id}/pause", headers=auth_headers)
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    assert client.get(f"{API}/approvals", headers=auth_headers).json()["items"] == []
    quiet = _close_bar(bridge, clock, _bar_at(1), SIGNAL)
    assert quiet.status_code == 200 and len(_decisions(client, auth_headers, base, dep_id)) == 1
    _start(client, auth_headers, base, bridge, clock, dep_id)


def test_stop_can_close_the_bots_positions_and_delete_removes_a_stopped_bot(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, on_stop="close")
    bridge.positions.append(position(777, "EURUSD.m"))
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    assert client.delete(f"{base}/deployments/{dep_id}", headers=auth_headers).status_code == 409
    stopped = client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers).json()
    assert stopped["deployment"]["status"] == "stopped" and len(stopped["close_orders"]) == 1
    assert stopped["close_orders"][0]["position_ticket"] != 777
    _carry(clock, bridge)
    assert [p["ticket"] for p in bridge.positions] == [777]
    assert client.delete(f"{base}/deployments/{dep_id}", headers=auth_headers).status_code == 204
    assert db.scalar(select(Mt5Decision.id)) is None
    assert db.scalar(select(Mt5Order.id).where(Mt5Order.source == f"bot:{dep_id}")) is not None


# ------------------------------------------------------------------ results, privacy, logs


def test_results_come_from_the_stored_deals(client, auth_headers, db, user, clock, switches):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    empty = client.get(f"{base}/deployments/{dep_id}/results", headers=auth_headers).json()
    assert empty["trades"] == 0 and empty["win_rate"] is None and empty["profit"] == "0.00"
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    _carry(clock, bridge)
    _close_bar(bridge, clock, _bar_at(1), DOWN)
    _carry(clock, bridge)
    got = client.get(f"{base}/deployments/{dep_id}/results", headers=auth_headers).json()
    assert got["trades"] == 1 and got["open_trades"] == 0 and got["wins"] == 0
    assert got["commission"] == "-1.40" and got["profit"] == "-1.40" and got["win_rate"] == "0.0"
    assert got["largest_loss"] == "-1.40" and got["swap"] == "0.00" and got["currency"] == "USD"
    assert got["items"][0]["side"] == "buy" and got["items"][0]["closed_at"] is not None


def test_another_users_bot_connection_and_approvals_are_not_found(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, version_id = _running(
        client, auth_headers, db, user, clock, mode="approval"
    )
    stranger = _other_user(db)
    for path in ("deployments", f"deployments/{dep_id}", f"deployments/{dep_id}/decisions"):
        assert client.get(f"{base}/{path}", headers=stranger).status_code == 404
    for verb in ("start", "pause", "stop"):
        assert (
            client.post(f"{base}/deployments/{dep_id}/{verb}", headers=stranger).status_code == 404
        )
    assert client.delete(f"{base}/deployments/{dep_id}", headers=stranger).status_code == 404
    assert _create(client, stranger, base, version_id).status_code == 404


def test_the_token_never_reaches_the_logs_when_bars_arrive(
    client, auth_headers, db, user, clock, switches, caplog
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    with caplog.at_level(logging.DEBUG):
        _close_bar(bridge, clock, _bar_at(0), SIGNAL)
        bridge.send_bars("EURUSD.m", "M5", [{"time": "bad"}])
        _carry(clock, bridge)
    assert bridge.token not in caplog.text
