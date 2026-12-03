# ruff: noqa: F811 (the fixtures come from test_mt5_orders and test_mt5_bots)
"""Fixes from the code review of MT5 steps 1 to 3 (W-5F), order path: docs/29 section 15."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import get_settings
from app.db.models import Mt5Connection, Mt5Deployment, Mt5Order
from app.mt5 import clean, limits
from app.mt5 import orders as order_flow
from app.mt5 import service as mt5_service
from tests.mt5_fake_bridge import FakeBridge, deal, position
from tests.test_mt5_bots import (  # noqa: F401
    SIGNAL,
    _bar_at,
    _bot_orders,
    _carry,
    _close_bar,
    _decisions,
    _dep,
    _running,
    clock,
    switches,
)
from tests.test_mt5_orders import (  # noqa: F401
    API,
    BUY,
    BUY_WITH_STOPS,
    _log,
    _one,
    _place,
    _queued,
    _ready,
    _refused,
    _risk,
    switch_on,
)


def _connection(db, base) -> Mt5Connection:
    row = db.get(Mt5Connection, base.rsplit("/", 1)[1])
    db.refresh(row)
    return row


# ------------------------------------------------------------------ 1. conditional transitions


def test_a_sweep_that_read_an_order_earlier_cannot_overwrite_one_a_check_in_delivered(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.check_in()  # delivered: the order is now `sent`
    row = db.get(Mt5Order, queued["id"])
    db.refresh(row)
    assert row.status == "sent"
    set_committed_value(row, "status", "queued")  # what a sweep that read it earlier believes
    moved = order_flow._finish(db, row, "expired", "too old", clock.now, expected=("queued",))
    assert moved is False
    db.refresh(row)
    assert row.status == "sent" and row.finished_at is None and row.reason == ""


def test_unknown_never_overwrites_a_recorded_result(client, auth_headers, db, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    bridge.carry_out(sent)
    row = db.get(Mt5Order, queued["id"])
    db.refresh(row)
    assert row.status == "done"
    set_committed_value(row, "status", "sent")  # the sweep read it before the result arrived
    assert order_flow._mark_unknown(db, row, "no result within 10 seconds") is False
    db.refresh(row)
    assert row.status == "done" and row.fill_price is not None


def test_a_late_result_is_a_repeat_when_the_order_already_settled(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    row = db.get(Mt5Order, queued["id"])
    bridge.carry_out(sent)
    first = bridge.results[-1]
    assert bridge.report(sent["id"], "rejected", "again").json()["repeat"] is True
    db.refresh(row)
    assert row.status == "done" and first["outcome"] == "done"


# ------------------------------------------------------------------ 2. delivery is re-gated


def test_the_kill_switch_turned_on_after_queuing_stops_the_delivery(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    row = _connection(db, base)
    row.risk_kill_switch = True  # set behind the route's back, e.g. by another process
    db.commit()
    assert bridge.check_in().json()["orders"] == []
    got = _one(client, auth_headers, base, queued["id"])
    assert got["status"] == "cancelled" and "kill switch" in got["reason"]


def test_a_closing_order_is_still_delivered_with_the_kill_switch_on(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(7, volume="0.01")]
    bridge.cycle()
    closing = _queued(
        _place(client, auth_headers, base, action="close_position", position_ticket=7)
    )
    row = _connection(db, base)
    row.risk_kill_switch = True
    db.commit()
    assert [o["id"] for o in bridge.check_in().json()["orders"]] == [closing["id"]]


def test_the_server_switch_turned_off_after_queuing_stops_the_delivery(
    client, auth_headers, clock, switch_on, monkeypatch
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", False)
    assert bridge.check_in().json()["orders"] == []
    got = _one(client, auth_headers, base, queued["id"])
    assert got["status"] == "cancelled" and "switched off" in got["reason"]


def test_a_real_account_gets_no_order_even_when_one_was_queued(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    row = _connection(db, base)
    order = db.get(Mt5Order, queued["id"])
    row.account_json = {**row.account_json, "trade_mode": "real"}
    assert "not a demo account" in order_flow.regate(db, row, order)


def test_a_bot_order_is_cancelled_when_its_bot_is_no_longer_running(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["status"] == "queued"
    dep = db.get(Mt5Deployment, dep_id)
    dep.status = "paused"  # changed behind the route's back, so nothing cancelled the order yet
    db.commit()
    _carry(clock, bridge)
    got = _one(client, auth_headers, base, order["id"])
    assert got["status"] == "cancelled" and "no longer running" in got["reason"]
    assert bridge.positions == []


# ------------------------------------------------------------------ 3. kill switch, stop, pause


def test_turning_the_kill_switch_on_cancels_every_queued_opening_order_at_once(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(7, volume="0.01")]
    bridge.cycle()
    _risk(client, auth_headers, base, max_open_positions=10, max_total_lots="5")
    opening = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    limit = _queued(
        _place(
            client,
            auth_headers,
            base,
            action="limit",
            symbol="EURUSD.m",
            side="buy",
            volume="0.01",
            price="1.07500",
            sl="1.07000",
            tp="1.08000",
        )
    )
    closing = _queued(
        _place(client, auth_headers, base, action="close_position", position_ticket=7)
    )
    _risk(client, auth_headers, base, kill_switch=True)
    for order in (opening, limit):  # no check-in has happened since
        got = _one(client, auth_headers, base, order["id"])
        assert got["status"] == "cancelled" and "kill switch" in got["reason"]
    assert _one(client, auth_headers, base, closing["id"])["status"] == "queued"


def test_pausing_a_bot_cancels_its_queued_entry(client, auth_headers, db, user, clock, switches):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock)
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["status"] == "queued"
    paused = client.post(f"{base}/deployments/{dep_id}/pause", headers=auth_headers)
    assert paused.status_code == 200, paused.text
    got = _one(client, auth_headers, base, order["id"])
    assert got["status"] == "cancelled" and "paused" in got["reason"]
    _carry(clock, bridge)
    assert bridge.positions == []


def test_a_bot_stopped_with_close_closes_an_entry_that_was_already_sent(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, on_stop="close")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    sent = bridge.check_in().json()["orders"][0]  # the entry is on its way to the terminal
    assert sent["id"] == order["id"]
    stopped = client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    assert stopped.status_code == 200, stopped.text
    bridge.carry_out(sent)  # it fills after the stop
    assert len(bridge.positions) == 1
    for _ in range(3):  # the next check-ins follow it and close the position
        _carry(clock, bridge)
    assert bridge.positions == []
    orders = _bot_orders(client, auth_headers, base, dep_id)
    assert sorted(o["action"] for o in orders) == ["close_position", "market"]


def test_a_bot_stopped_without_close_leaves_a_late_fill_alone(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id, _ = _running(client, auth_headers, db, user, clock, on_stop="keep")
    _close_bar(bridge, clock, _bar_at(0), SIGNAL)
    sent = bridge.check_in().json()["orders"][0]
    client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    bridge.carry_out(sent)
    for _ in range(3):
        _carry(clock, bridge)
    assert len(bridge.positions) == 1


# ------------------------------------------------------------------ 4. expiry margin


def test_an_order_with_less_than_1500_ms_left_is_expired_not_handed_out(
    client, auth_headers, clock, switch_on, monkeypatch
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    monkeypatch.setattr("app.api.mt5.bot_engine.tick", lambda *_: clock.advance(seconds=3.6))
    reply = bridge.check_in().json()  # the tick took long: 1.4 s are left when the reply is built
    assert reply["orders"] == []
    got = _one(client, auth_headers, base, queued["id"])
    assert got["status"] == "expired" and "1.5 seconds" in got["reason"]


def test_the_time_left_is_counted_when_the_reply_is_built_after_the_tick(
    client, auth_headers, clock, switch_on, monkeypatch
):
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    monkeypatch.setattr("app.api.mt5.bot_engine.tick", lambda *_: clock.advance(seconds=1))
    (sent,) = bridge.check_in().json()["orders"]
    assert 3500 <= sent["expires_in_ms"] <= 4000  # not the 5000 of the start of the request


# ------------------------------------------------------------------ 5. the tick's own time


def _tick_aged(bridge, name, bid, ask, seconds, digits=5):
    bridge.tick(
        name, bid, ask, digits, bridge.now_ms() + bridge.offset * 1000 - int(seconds * 1000)
    )


def test_an_opening_order_is_refused_on_a_tick_older_than_10_seconds_by_its_own_time(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _tick_aged(bridge, "EURUSD.m", "1.08012", "1.08020", 12)  # received just now, but 12 s old
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "quote_tick_fresh")
    assert "12 seconds old" in refused["reason"]
    _tick_aged(bridge, "EURUSD.m", "1.08012", "1.08020", 4)
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))


def test_a_stale_tick_does_not_stop_a_close(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(7, volume="0.01")]
    _tick_aged(bridge, "EURUSD.m", "1.08012", "1.08020", 30)
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, action="close_position", position_ticket=7))


def test_the_age_of_a_quote_is_counted_through_the_server_offset(client, auth_headers, clock):
    now = clock.now
    ms = int(now.timestamp() * 1000)
    assert order_flow.quote_age(ms + 7_200_000, 7200, now) == timedelta(0)
    assert order_flow.quote_age(ms + 7_200_000 - 12_000, 7200, now) == timedelta(seconds=12)
    assert order_flow.quote_age(ms, None, now) is None  # no offset known: cannot say


# ------------------------------------------------------------------ 6. amounts, unreadable results


def test_an_amount_too_large_for_the_columns_is_a_422_not_a_500(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    for field, value in (("volume", "1" + "0" * 20), ("sl", "1e30"), ("price", "9" * 25)):
        body = {**BUY, field: value}
        got = _place(client, auth_headers, base, **body)
        assert got.status_code == 422, (field, got.text)
    with pytest.raises(Exception, match="too large"):
        clean.amount("9" * 14, "price")
    assert clean.amount("9" * 13, "price") == "9" * 13


def test_a_result_that_cannot_be_stored_is_kept_trimmed_and_answered(
    client, auth_headers, db, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.check_in()
    got = bridge.report(queued["id"], "done", "x" * 350, price="9" * 30)
    assert got.status_code == 200 and got.json()["status"] == "unknown"  # no endless retry
    row = db.get(Mt5Order, queued["id"])
    db.refresh(row)
    assert row.status == "unknown" and row.fill_price is None
    assert row.broker_message.startswith("unreadable result") and len(row.broker_message) <= 200
    assert queued["id"] not in [o["id"] for o in bridge.check_in().json()["orders"]]


# ------------------------------------------------------------------ 7. an unknown cancel


def _pending_limit(client, auth_headers, base, bridge):
    placed = _queued(
        _place(
            client,
            auth_headers,
            base,
            action="limit",
            symbol="EURUSD.m",
            side="buy",
            volume="0.01",
            price="1.07500",
            sl="1.07000",
            tp="1.08000",
        )
    )
    bridge.cycle()
    bridge.cycle()
    return placed, bridge.orders[0]["ticket"]


def test_an_unknown_cancel_is_done_when_the_deals_show_no_fill(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _, ticket = _pending_limit(client, auth_headers, base, bridge)
    cancel = _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=ticket))
    sent = bridge.check_in().json()["orders"][0]
    bridge.carry_out(sent, answer=False)  # cancelled at the broker; the report is lost
    clock.advance(seconds=11)
    bridge.cycle()
    bridge.cycle()
    got = _one(client, auth_headers, base, cancel["id"])
    assert got["status"] == "done" and "no fill" in got["reason"] and got["result"]["price"] is None


def test_an_unknown_cancel_records_the_fill_when_the_pending_order_filled_instead(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _, ticket = _pending_limit(client, auth_headers, base, bridge)
    cancel = _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=ticket))
    bridge.check_in()  # handed out, never carried out, never answered
    bridge.orders = []  # the pending order filled just before: it is not pending any more
    bridge.deals.append(
        deal(
            9100,
            order=ticket,
            position_id=ticket,
            symbol="EURUSD.m",
            entry="in",
            volume="0.01",
            price="1.07500",
            time_msc=bridge.now_ms(),
        )
    )
    clock.advance(seconds=11)
    bridge.cycle()
    bridge.cycle()
    got = _one(client, auth_headers, base, cancel["id"])
    assert got["status"] == "done" and "had filled" in got["reason"]
    assert got["result"]["price"] == "1.07500" and got["result"]["deal_ticket"] == 9100


def test_an_unknown_cancel_waits_while_the_deals_are_not_in_step(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _, ticket = _pending_limit(client, auth_headers, base, bridge)
    cancel = _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=ticket))
    sent = bridge.check_in().json()["orders"][0]
    bridge.orders = []
    clock.advance(seconds=11)
    reply = bridge.check_in(deals_total=bridge.deals.__len__() + 5)  # deals still arriving
    assert reply.status_code == 200
    assert _one(client, auth_headers, base, cancel["id"])["status"] == "unknown"
    assert sent["id"] == cancel["id"]


# ------------------------------------------------------------------ 8. the bridge's routes


def test_a_bad_body_to_a_bridge_route_never_echoes_the_body_or_the_token(
    client, auth_headers, clock
):
    secret = "tok-" + "s3cret" * 5
    bad = client.post(f"{API}/bridge/check-in", json={"token": secret, "account": "nope"})
    assert bad.status_code == 422
    assert secret not in bad.text and "nope" not in bad.text and "input" not in bad.text
    body = bad.json()["error"]
    assert body["code"] == "VALIDATION_ERROR" and "body.account" in body["details"]["fields"]
    results = client.post(f"{API}/bridge/order-results", json={"token": secret, "id": 5})
    assert results.status_code == 422 and secret not in results.text
    # a route that is not the bridge's keeps the standard answer
    assert (
        "detail"
        in client.post(f"{API}/connections", json={"label": 5}, headers=auth_headers).json()
    )


def test_order_results_are_rate_limited_like_check_ins(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    limits.reset()
    statuses = [bridge.report("f" * 32, "done", "x").status_code for _ in range(32)]
    assert statuses[:30] == [404] * 30  # unknown order, but accepted for processing
    assert statuses[30:] == [429, 429]
    limits.reset()


def test_repeated_unknown_tokens_from_one_client_are_slowed_down(client, clock):
    limits.reset()
    codes = [FakeBridge(client, f"nobody-{i}" * 4).check_in().status_code for i in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
    limits.reset()


def test_the_limits_are_per_window(clock):
    assert limits.hit("k", 2, 10, now=0.0) and limits.hit("k", 2, 10, now=1.0)
    assert limits.hit("k", 2, 10, now=2.0) is False
    assert limits.hit("k", 2, 10, now=20.0)
    limits.reset()
    assert mt5_service.UNKNOWN_TOKENS[0] == 10
