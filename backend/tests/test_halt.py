"""T-01, "stop means stop" (D152): what a kill switch, Stop, Pause and Close all really stop.

India: the global kill switch covers a manual paper step too. MT5: a limit or stop order this app
left waiting at the terminal is cancelled; one placed in the terminal is never touched."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.config import get_settings
from tests.mt5_fake_bridge import pending, position
from tests.test_mt5_orders import Clock, _log, _place, _queued, _ready, _risk
from tests.test_mt5_tlb_bot import BASE, _bot_orders, make_bot, run_bars, run_bars_from, setup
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

LIMIT = {
    "action": "limit",
    "symbol": "EURUSD.m",
    "side": "buy",
    "volume": "0.01",
    "price": "1.07500",
    "sl": "1.07000",
    "tp": "1.08000",
}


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


def _settle(bridge, clock, times=3):
    """A few timer events of the bridge: a cancel is queued at one, carried out, and the
    pending order is gone from the next report."""
    for _ in range(times):
        clock.advance(milliseconds=250)
        bridge.cycle()


def _cancels(client, headers, base):
    return _log(client, headers, base, action="cancel_order")["items"]


def _resting_limit(client, headers, base, bridge, clock):
    """A limit this app placed, waiting at the terminal."""
    _queued(_place(client, headers, base, **LIMIT))
    _settle(bridge, clock)
    (resting,) = bridge.orders
    return resting


def _terminal_order(bridge, ticket=999):
    """A pending order the owner placed in the terminal: no tag of ours."""
    bridge.orders.append(pending(ticket, comment="mine"))


def _limit_bot(client, headers, db, user, clock):
    """A Trendline Breaker bot with one buy limit resting at the line."""
    bridge, base, version_id = setup(client, headers, db, user, clock, entry_mode="limit_at_line")
    dep_id = make_bot(client, headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE[:7])
    assert len(bridge.orders) == 1
    return bridge, base, dep_id


# ------------------------------------------------------------------ India paper


def test_the_global_kill_switch_blocks_a_manual_paper_step(client, auth_headers, instrument, db):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    on = client.put("/api/v1/system/kill-switch", json={"enabled": True}, headers=auth_headers)
    assert on.status_code == 200, on.text

    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    result = _step(client, auth_headers, dep["id"])

    assert result["filled"] == 0
    assert result["blocked"] > 0
    assert _get(client, auth_headers, f"/accounts/{account_id}/orders") == []
    events = _get(client, auth_headers, f"/accounts/{account_id}/risk-events")
    assert "KILL_SWITCH" in {e["rule"] for e in events}
    # the account's own switch was never touched
    assert (
        client.get(f"{PAPER}/accounts/{account_id}", headers=auth_headers).json()["kill_switch"]
        is False
    )


# ------------------------------------------------------------------ MT5: the kill switch


def test_the_kill_switch_cancels_the_resting_orders_this_app_placed_and_no_other(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    _resting_limit(client, auth_headers, base, bridge, clock)
    _terminal_order(bridge)

    _risk(client, auth_headers, base, kill_switch=True)
    _settle(bridge, clock)

    assert [o["ticket"] for o in bridge.orders] == [999]
    (cancel,) = _cancels(client, auth_headers, base)
    assert cancel["status"] == "done" and cancel["source"] == "manual"


def test_a_resting_order_is_left_alone_while_nothing_is_halted(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    _resting_limit(client, auth_headers, base, bridge, clock)

    _settle(bridge, clock, times=5)

    assert len(bridge.orders) == 1
    assert _cancels(client, auth_headers, base) == []


def test_an_order_still_on_its_way_at_the_kill_is_cancelled_when_it_appears(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **LIMIT))
    handed = bridge.check_in().json()["orders"]  # sent to the terminal, not carried out yet

    _risk(client, auth_headers, base, kill_switch=True)
    bridge.carry_out(handed[0])
    assert len(bridge.orders) == 1
    _settle(bridge, clock)

    assert bridge.orders == []


def test_a_terminal_that_was_offline_is_dealt_with_when_it_returns(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    _resting_limit(client, auth_headers, base, bridge, clock)

    clock.advance(minutes=5)  # the bridge is silent
    _risk(client, auth_headers, base, kill_switch=True)
    assert _cancels(client, auth_headers, base) == []  # nothing is queued for a silent terminal
    _settle(bridge, clock)

    assert bridge.orders == []


def test_nothing_is_written_while_the_bridge_has_trading_switched_off(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    _resting_limit(client, auth_headers, base, bridge, clock)
    bridge.trading_allowed = False

    _risk(client, auth_headers, base, kill_switch=True)
    _settle(bridge, clock, times=5)
    assert _cancels(client, auth_headers, base) == []

    bridge.trading_allowed = True
    _settle(bridge, clock)
    assert bridge.orders == []


def test_a_refused_cancel_is_not_repeated_at_every_check_in(client, auth_headers, clock, switches):
    bridge, base = _ready(client, auth_headers)
    _resting_limit(client, auth_headers, base, bridge, clock)
    _risk(client, auth_headers, base, kill_switch=True)

    def refuse_next_cycle():
        clock.advance(milliseconds=250)
        for order in bridge.cycle(carry_orders=False)["orders"]:
            bridge.report(order["id"], "rejected", "close to the market", retcode=10029)

    for _ in range(6):
        refuse_next_cycle()
    assert [c["status"] for c in _cancels(client, auth_headers, base)] == ["rejected"]

    clock.advance(seconds=31)
    _settle(bridge, clock)
    assert bridge.orders == []
    assert len(_cancels(client, auth_headers, base)) == 2


# ------------------------------------------------------------------ MT5: stop and pause a bot


@pytest.mark.parametrize("control", ["stop", "pause"])
def test_stopping_or_pausing_a_bot_cancels_its_resting_limit(
    client, auth_headers, db, user, clock, switches, control
):
    bridge, base, dep_id = _limit_bot(client, auth_headers, db, user, clock)
    _terminal_order(bridge)

    done = client.post(f"{base}/deployments/{dep_id}/{control}", headers=auth_headers)
    assert done.status_code == 200, done.text
    _settle(bridge, clock)

    assert [o["ticket"] for o in bridge.orders] == [999]
    events = client.get(f"{base}/deployments/{dep_id}", headers=auth_headers).json()["events"]
    assert any(e["kind"] == "resting_cancelled" for e in events)


def test_stopping_a_bot_leaves_an_order_placed_by_hand(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id = _limit_bot(client, auth_headers, db, user, clock)
    _queued(_place(client, auth_headers, base, **LIMIT))
    _settle(bridge, clock)
    assert len(bridge.orders) == 2

    client.post(f"{base}/deployments/{dep_id}/stop", headers=auth_headers)
    _settle(bridge, clock)

    assert [o["price"] for o in bridge.orders] == ["1.07500"]


def test_a_killed_bot_does_not_move_its_resting_limit(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, dep_id = _limit_bot(client, auth_headers, db, user, clock)
    _risk(client, auth_headers, base, kill_switch=True)
    bridge.trading_allowed = False  # the limit cannot be cancelled yet, so it still rests

    run_bars_from(bridge, clock, [BASE[7]], 7)  # bar 7 would move the line

    actions = [o["action"] for o in _bot_orders(client, auth_headers, base, dep_id)]
    assert "modify_order" not in actions


# ------------------------------------------------------------------ MT5: close all


def test_close_all_also_cancels_the_resting_orders_this_app_placed(
    client, auth_headers, clock, switches
):
    bridge, base = _ready(client, auth_headers)
    resting = _resting_limit(client, auth_headers, base, bridge, clock)
    _terminal_order(bridge)
    bridge.positions = [position(41, "EURUSD.m", volume="0.02")]
    _settle(bridge, clock, times=1)

    done = client.post(f"{base}/close-all", headers=auth_headers)
    assert done.status_code == 201, done.text
    items = done.json()["items"]

    assert [(o["action"], o["status"]) for o in items] == [
        ("cancel_order", "queued"),
        ("close_position", "queued"),
    ]
    assert items[0]["order_ticket"] == resting["ticket"]
    _settle(bridge, clock)
    assert [o["ticket"] for o in bridge.orders] == [999]
