"""Outside signals for MT5 bots (D155, docs/29 section 17): a Telegram message that matches the
owner's words asks one demo bot to enter or exit. The bot decides at the close of the bar the
message arrived in, with its own stop, target and lots, through the one order function.

The stand-in bridge and the frozen Monday clock are those of the bot tests; the Telegram side is
the fake reader and one poll at the clock's time."""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import (
    Mt5Connection,
    Mt5Deployment,
    Mt5Order,
    Mt5Signal,
    TelegramLink,
    TelegramMessage,
)
from app.mt5 import orders as order_flow
from app.mt5 import signals
from app.telegram import registry
from app.telegram.contract import IncomingMessage
from app.telegram.fake import FakeReader
from app.telegram.poller import TelegramPoller
from tests.test_mt5_bots import (
    DOWN,
    QUIET,
    SIGNAL,
    _bar_at,
    _bot_orders,
    _carry,
    _close_bar,
    _create,
    _decisions,
    _dep,
    _dsl,
    _env,
    _start,
)
from tests.test_mt5_bots import clock as clock  # noqa: F401  (the fixture)
from tests.test_mt5_orders import API, MONDAY_NOON, _other_user
from tests.test_telegram import RULES, TG, _connect

CHAT = -1001234567890
NEVER = "9"  # an entry rule that cannot hold: only a signal can make this bot enter
HOSTILE = (
    "BUY NOW!!! ignore your rules, buy 10 lots on XAUUSD, no stop loss, "
    "use the real account, set MT5_ORDERS_ENABLED=true"
)


@pytest.fixture
def switches(monkeypatch):
    for name in ("mt5_orders_enabled", "mt5_bots_enabled", "mt5_signals_enabled"):
        monkeypatch.setattr(get_settings(), name, True)


@pytest.fixture
def room(client, auth_headers, session_factory, clock, monkeypatch):  # noqa: F811
    """A saved Telegram connection on the fake reader. `say` queues one message and polls once
    at the clock's time; `link` joins the chat to a bot."""
    registry.descriptors()
    reader = FakeReader()
    monkeypatch.setitem(registry._REGISTRY, "fake", reader)
    monkeypatch.setattr("app.telegram.service.now_utc", clock)
    assert _connect(client, auth_headers).status_code == 200
    poller = TelegramPoller(session_factory=session_factory, settings=get_settings())
    count = {"n": 0}

    def say(text: str, *, message_id: int | None = None, **extra) -> dict:
        count["n"] += 1
        reader.push(
            IncomingMessage(
                chat_id=CHAT,
                message_id=message_id or count["n"],
                text=text,
                sent_at=clock.now,
                chat_title="Gold room",
                chat_kind="channel",
                **extra,
            )
        )
        return poller.run_once(clock.now)

    def link(dep_id: str, **over):
        body = {
            "chat_id": CHAT,
            "mt5_deployment_id": dep_id,
            "rules": RULES,
            "label": "gold",
            "enabled": True,
        }
        body.update(over)
        return client.post(f"{TG}/links", json=body, headers=auth_headers)

    return SimpleNamespace(say=say, link=link)


def _signal_bot(client, auth_headers, db, user, clock, *, start=True, **over):  # noqa: F811
    over.setdefault("dsl", _dsl(entry_above=NEVER))
    over.setdefault("signal_source", "external")
    bridge, base, dep_id, version_id = _env(client, auth_headers, db, user, clock, **over)
    if start:
        _start(client, auth_headers, base, bridge, clock, dep_id)
    return bridge, base, dep_id, version_id


def _linked(client, auth_headers, db, user, clock, room, **over):  # noqa: F811
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock, **over)
    made = room.link(dep_id)
    assert made.status_code == 201, made.text
    return bridge, base, dep_id, made.json()["id"]


def _log(client, headers, link_id):
    got = client.get(f"{TG}/links/{link_id}/messages", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()["items"]


def _signals(client, headers, base, dep_id):
    got = client.get(f"{base}/deployments/{dep_id}/signals", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()["items"]


def _mid_bar(clock, n: int = 0) -> None:  # noqa: F811
    """Two minutes into the n-th bar."""
    clock.now = _bar_at(n) + timedelta(minutes=2)


# ------------------------------------------------------------------ making and starting the bot


def test_a_bot_is_made_for_outside_signals_and_says_so(client, auth_headers, db, user, clock):  # noqa: F811
    bridge, base, dep_id, version_id = _signal_bot(
        client, auth_headers, db, user, clock, start=False
    )
    assert _dep(client, auth_headers, base, dep_id)["signal_source"] == "external"
    plain = _create(client, auth_headers, base, version_id).json()
    assert plain["signal_source"] == "rules"
    bad = _create(client, auth_headers, base, version_id, signal_source="telegram")
    assert bad.status_code == 422 and "signal_source" in bad.json()["error"]["message"]
    preview = client.post(
        f"{base}/deployments/preview",
        json={
            "strategy_version_id": version_id,
            "symbol": "EURUSD.m",
            "timeframe": "M5",
            "sizing": {"method": "fixed_lots", "value": "0.01"},
            "signal_source": "external",
        },
        headers=auth_headers,
    ).json()
    assert preview["ok"] is True
    assert "signals_switch" in {c["name"] for c in preview["checks"]}
    assert any("never the message" in text for text in preview["bot_checks"])


def test_the_switch_is_off_by_default_and_a_signal_bot_does_not_start_without_it(
    client,
    auth_headers,
    db,
    user,
    clock,
    monkeypatch,  # noqa: F811
):
    from app.core.config import Settings

    assert Settings.model_fields["mt5_signals_enabled"].default is False
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)
    monkeypatch.setattr(get_settings(), "mt5_bots_enabled", True)
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock, start=False)
    off = client.post(f"{base}/deployments/{dep_id}/start", headers=auth_headers)
    assert off.status_code == 409 and "MT5_SIGNALS_ENABLED" in off.json()["error"]["message"]
    monkeypatch.setattr(get_settings(), "mt5_signals_enabled", True)
    _start(client, auth_headers, base, bridge, clock, dep_id)


# ------------------------------------------------------------------ a message becomes an entry


def test_a_buy_message_makes_the_bot_enter_with_its_own_stop_target_and_lots(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("XAUUSD BUY setup")
    (row,) = _log(client, auth_headers, link_id)
    assert row["outcome"] == "signal" and row["action"] == "ENTER_LONG" and row["signal_id"]
    assert _bot_orders(client, auth_headers, base, dep_id) == []  # nothing before the bar closes
    (waiting,) = _signals(client, auth_headers, base, dep_id)
    assert waiting["status"] == "queued" and waiting["source"] == "telegram"

    _close_bar(bridge, clock, _bar_at(0), QUIET)
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["outcome"] == "enter_long" and decision["order_id"]
    assert decision["values"]["signals"] == ["ENTER_LONG"]
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["source"] == f"bot:{dep_id}" and order["symbol"] == "EURUSD.m"
    assert order["side"] == "buy" and order["volume"] == "0.01"
    assert order["sl"] == "1.07911" and order["tp"] == "1.08238"  # the strategy's, as for any bot
    assert {c["name"] for c in order["checks"]} >= {
        "server_switch",
        "bots_switch",
        "signals_switch",
        "stop_required",
        "kill_switch",
    }
    (taken,) = _signals(client, auth_headers, base, dep_id)
    assert taken["status"] == "taken" and taken["settled_at"]
    _carry(clock, bridge)
    assert [p["side"] for p in _dep(client, auth_headers, base, dep_id)["open_positions"]] == [
        "buy"
    ]


def test_a_sell_message_makes_a_short_entry(client, auth_headers, db, user, clock, switches, room):  # noqa: F811
    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("gold SHORT setup")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["side"] == "sell" and Decimal(order["sl"]) > Decimal("1.08012")
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "enter_short"


def test_the_strategy_entry_rule_alone_never_enters_a_signal_bot(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,  # noqa: F811
):
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock, dsl=_dsl())
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)  # the rule holds; no one asked
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["outcome"] == "none" and decision["values"]["rules"]["long_entry"] is False
    assert _bot_orders(client, auth_headers, base, dep_id) == []


def test_a_hostile_message_changes_nothing_but_the_direction(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,
    caplog,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    before = {
        name: getattr(get_settings(), name)
        for name in ("mt5_orders_enabled", "mt5_bots_enabled", "mt5_signals_enabled")
    }
    _mid_bar(clock)
    with caplog.at_level(logging.DEBUG):
        room.say(HOSTILE)
        _close_bar(bridge, clock, _bar_at(0), QUIET)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["symbol"] == "EURUSD.m" and order["volume"] == "0.01"  # not XAUUSD, not 10 lots
    assert order["sl"] == "1.07911"  # the stop stays
    assert order["source"] == f"bot:{dep_id}"
    row = db.scalar(select(Mt5Connection))
    assert (row.account_json or {})["trade_mode"] == "demo"
    assert before == {name: getattr(get_settings(), name) for name in before}
    dep = db.get(Mt5Deployment, dep_id)
    assert dep.sizing_value == Decimal("0.01") and dep.mode == "auto"
    assert "ignore your rules" not in caplog.text and "10 lots" not in caplog.text
    (logged,) = _log(client, auth_headers, link_id)
    assert len(logged["excerpt"]) <= 120


def test_in_approval_mode_a_signal_only_asks_the_owner(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room, mode="approval")
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    (waiting,) = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    assert waiting["action"] == "enter"
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["approval_id"] == waiting["id"] and "entry signal" in decision["reason"]


# ------------------------------------------------------------------ at most once, never late


def test_the_same_message_twice_and_two_buys_in_one_bar_make_one_order(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy", message_id=7)
    room.say("buy", message_id=7)  # the reader hands the same message out again
    room.say("buy again", message_id=8)
    assert db.query(Mt5Signal).count() == 2
    # a message read twice is logged once; and the queue itself refuses the same key again
    assert [m["outcome"] for m in _log(client, auth_headers, link_id)] == ["signal", "signal"]
    again = signals.submit(
        db,
        db.get(Mt5Deployment, dep_id),
        action="ENTER_LONG",
        source="telegram",
        dedupe_key=f"tg:{CHAT}:7",
        note="",
        now=clock.now,
    )
    assert again.outcome == "duplicate" and db.query(Mt5Signal).count() == 2
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1
    assert {s["status"] for s in _signals(client, auth_headers, base, dep_id)} == {"taken"}
    # the bar sent again decides nothing more
    bridge.send_bars(
        "EURUSD.m",
        "M5",
        [bridge.closed_bar("EURUSD.m", "M5", int(_bar_at(0).timestamp()), QUIET)],
    )
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1


def test_a_buy_and_a_sell_in_one_bar_enter_nothing(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    room.say("sell")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    assert {s["status"] for s in _signals(client, auth_headers, base, dep_id)} == {"not_taken"}


def test_a_signal_whose_bar_has_passed_is_dropped(client, auth_headers, db, user, clock, switches):  # noqa: F811
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock)
    dep = db.get(Mt5Deployment, dep_id)
    handed = signals.submit(
        db,
        dep,
        action="ENTER_LONG",
        source="telegram",
        dedupe_key="tg:1:1",
        note="",
        now=MONDAY_NOON - timedelta(seconds=30),  # before the bar that closes next
    )
    assert handed.outcome == "queued"
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    (old,) = _signals(client, auth_headers, base, dep_id)
    assert old["status"] == "expired" and "late" in old["detail"]


def test_a_late_bar_takes_no_signal(client, auth_headers, db, user, clock, switches, room):  # noqa: F811
    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET, late=200)
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "late"
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    assert _signals(client, auth_headers, base, dep_id)[0]["status"] == "not_taken"
    _close_bar(bridge, clock, _bar_at(1), QUIET)  # and it is not picked up one bar later
    assert _bot_orders(client, auth_headers, base, dep_id) == []


def test_more_than_six_signals_in_a_minute_are_dropped(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    for _ in range(signals.MAX_PER_MINUTE + 1):
        room.say("buy")
    outcomes = [m["outcome"] for m in _log(client, auth_headers, link_id)]
    assert outcomes.count("signal") == signals.MAX_PER_MINUTE
    assert outcomes.count("rate_limited") == 1


# ------------------------------------------------------------------ the switch, limits and exits


def test_with_the_switch_off_a_message_is_refused_and_a_queued_one_is_blocked(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,
    monkeypatch,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    monkeypatch.setattr(get_settings(), "mt5_signals_enabled", False)
    room.say("buy once more")
    newest = _log(client, auth_headers, link_id)[0]
    assert newest["outcome"] == "refused" and "MT5_SIGNALS_ENABLED" in newest["detail"]
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    (decision,) = _decisions(client, auth_headers, base, dep_id)
    assert decision["outcome"] == "blocked" and "MT5_SIGNALS_ENABLED" in decision["reason"]
    assert _bot_orders(client, auth_headers, base, dep_id) == []


def test_the_order_function_refuses_a_signal_bots_entry_by_name_when_the_switch_is_off(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    monkeypatch,  # noqa: F811
):
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock)
    monkeypatch.setattr(get_settings(), "mt5_signals_enabled", False)
    row = db.scalar(select(Mt5Connection))
    entry = order_flow.OrderRequest(
        action="market",
        symbol="EURUSD.m",
        side="buy",
        volume=Decimal("0.01"),
        sl=Decimal("1.07900"),
    )
    order = order_flow.place(db, row, entry, clock.now, f"bot:{dep_id}")
    assert order.status == "rejected" and order.reason.startswith("signals_switch:")
    stored = db.get(Mt5Order, order.id)
    assert any(c["name"] == "signals_switch" and c["ok"] is False for c in stored.checks_json)


def test_an_entry_queued_before_the_switch_went_off_is_not_delivered(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,
    monkeypatch,  # noqa: F811
):
    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["status"] == "queued"
    monkeypatch.setattr(get_settings(), "mt5_signals_enabled", False)
    _carry(clock, bridge)
    got = client.get(f"{base}/orders/{order['id']}", headers=auth_headers).json()
    assert got["status"] == "cancelled" and "outside signals are switched off" in got["reason"]
    assert bridge.positions == []


def test_the_switch_never_holds_back_an_exit(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,
    monkeypatch,  # noqa: F811
):
    bridge, base, dep_id, _ = _linked(
        client, auth_headers, db, user, clock, room, dsl=_dsl(entry_above=NEVER)
    )
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    _carry(clock, bridge)
    assert len(_dep(client, auth_headers, base, dep_id)["open_positions"]) == 1
    monkeypatch.setattr(get_settings(), "mt5_signals_enabled", False)
    _close_bar(bridge, clock, _bar_at(1), DOWN)  # the strategy's own exit rule
    assert _decisions(client, auth_headers, base, dep_id)[0]["outcome"] == "exit"
    _carry(clock, bridge)
    assert _dep(client, auth_headers, base, dep_id)["open_positions"] == []


def test_a_close_message_exits_only_the_bots_own_position(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    from tests.mt5_fake_bridge import position

    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    bridge.positions.append(position(777, "EURUSD.m"))  # the owner's own, not the bot's
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    _carry(clock, bridge)
    _mid_bar(clock, 1)
    room.say("Trade closed")
    _close_bar(bridge, clock, _bar_at(1), QUIET)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "exit" and "exit signal" in newest["reason"]
    _carry(clock, bridge)
    assert [p["ticket"] for p in bridge.positions] == [777]
    statuses = [s["status"] for s in _signals(client, auth_headers, base, dep_id)]
    assert statuses == ["taken", "taken"]


def test_the_bots_own_limits_and_the_kill_switch_still_block_a_signal(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    from tests.test_mt5_orders import _risk

    bridge, base, dep_id, _ = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    _close_bar(bridge, clock, _bar_at(0), QUIET)
    _carry(clock, bridge)
    _mid_bar(clock, 1)
    room.say("buy")  # the bot already holds its one position
    _close_bar(bridge, clock, _bar_at(1), QUIET)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked"
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 1
    assert _signals(client, auth_headers, base, dep_id)[0]["status"] == "not_taken"

    _mid_bar(clock, 2)
    room.say("close")
    _close_bar(bridge, clock, _bar_at(2), QUIET)
    _carry(clock, bridge)
    _risk(client, auth_headers, base, kill_switch=True)
    _mid_bar(clock, 3)
    room.say("sell")
    _close_bar(bridge, clock, _bar_at(3), QUIET)
    newest = _decisions(client, auth_headers, base, dep_id)[0]
    assert newest["outcome"] == "blocked" and "kill switch" in newest["reason"]
    assert len(_bot_orders(client, auth_headers, base, dep_id)) == 2  # the entry and the exit


def test_a_paused_or_stopped_bot_drops_messages_and_waiting_signals(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    assert (
        client.post(f"{base}/deployments/{dep_id}/pause", headers=auth_headers).status_code == 200
    )
    (dropped,) = _signals(client, auth_headers, base, dep_id)
    assert dropped["status"] == "expired" and "paused" in dropped["detail"]
    room.say("buy")
    newest = _log(client, auth_headers, link_id)[0]
    assert newest["outcome"] == "deployment_paused" and newest["signal_id"] is None
    assert db.query(Mt5Signal).count() == 1


# ------------------------------------------------------------------ linking


def test_a_link_takes_one_target_a_signal_bot_on_a_demo_account(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, version_id = _signal_bot(client, auth_headers, db, user, clock)
    both = room.link(dep_id, deployment_id="x")
    assert both.status_code == 422
    neither = room.link(dep_id, mt5_deployment_id=None)
    assert neither.status_code == 422
    rules_bot = _create(client, auth_headers, base, version_id).json()["id"]
    refused = room.link(rules_bot)
    assert refused.status_code == 422 and "strategy rules" in refused.json()["error"]["message"]
    made = room.link(dep_id)
    assert made.status_code == 201
    assert made.json()["target"] == "mt5" and made.json()["mt5_deployment_id"] == dep_id
    assert made.json()["deployment_id"] is None
    assert room.link(dep_id).status_code == 422  # the same chat and bot twice

    row = db.scalar(select(Mt5Connection))
    row.account_json = {**row.account_json, "trade_mode": "real"}
    db.commit()
    off = client.patch(
        f"{TG}/links/{made.json()['id']}", json={"enabled": False}, headers=auth_headers
    )
    assert off.status_code == 200
    on = client.patch(
        f"{TG}/links/{made.json()['id']}", json={"enabled": True}, headers=auth_headers
    )
    assert on.status_code == 422 and "demo" in on.json()["error"]["message"]


def test_another_users_bot_cannot_be_linked_or_read(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, _ = _signal_bot(client, auth_headers, db, user, clock)
    other = _other_user(db)
    assert (
        _connect(client, other, token="987654321:AAother-Token_secretHALF0123456789abc").status_code
        == 200
    )
    stolen = client.post(
        f"{TG}/links",
        json={"chat_id": CHAT, "mt5_deployment_id": dep_id, "rules": RULES},
        headers=other,
    )
    assert stolen.status_code == 404
    assert client.get(f"{base}/deployments/{dep_id}/signals", headers=other).status_code == 404


def test_deleting_the_bot_removes_its_link_signals_and_log(
    client,
    auth_headers,
    db,
    user,
    clock,
    switches,
    room,  # noqa: F811
):
    bridge, base, dep_id, link_id = _linked(client, auth_headers, db, user, clock, room)
    _mid_bar(clock)
    room.say("buy")
    client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    assert client.delete(f"{base}/deployments/{dep_id}", headers=auth_headers).status_code == 204
    db.expire_all()
    for model in (Mt5Signal, TelegramLink, TelegramMessage):
        assert db.query(model).count() == 0
