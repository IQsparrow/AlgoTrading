"""MT5 bridge, step 2 (docs/29 section 12): orders on a demo account.

The stand-in bridge (mt5_fake_bridge.py) carries the orders out the way the real one does. Time is
frozen on a Monday at noon UTC so trading hours and the 3 and 5 second rules are exact."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.models import Mt5Connection, Mt5Order, User
from app.mt5 import orders as order_flow
from tests.mt5_fake_bridge import FakeBridge, pending, position, symbol

API = "/api/v1/mt5"
MONDAY_NOON = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
SATURDAY_NOON = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
BUY = {"action": "market", "symbol": "EURUSD.m", "side": "buy", "volume": "0.01"}
BUY_WITH_STOPS = {**BUY, "sl": "1.07900", "tp": "1.08300"}


class Clock:
    def __init__(self) -> None:
        self.now = MONDAY_NOON

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw: float) -> None:
        self.now += timedelta(**kw)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    for target in ("app.api.mt5.now_utc", "app.mt5.orders.now_utc", "app.mt5.service.now_utc"):
        monkeypatch.setattr(target, c)
    monkeypatch.setattr("app.mt5.service.MIN_INTERVAL", timedelta(0))
    return c


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)


def _ready(client, headers, *, trade_mode="demo", label="demo"):
    """A connection with its symbols synced and EURUSD.m and XAUUSD.m watched and quoted."""
    made = client.post(f"{API}/connections", json={"label": label}, headers=headers)
    assert made.status_code == 201, made.text
    base = f"{API}/connections/{made.json()['connection']['id']}"
    bridge = FakeBridge(client, made.json()["token"], trade_mode=trade_mode)
    bridge.symbols.append(symbol("USDJPY.m", digits=3))
    bridge.symbols = [s for s in bridge.symbols if s["name"] != "USDJPY.m"] + [
        symbol("USDJPY.m", digits=3)
    ]
    bridge.cycle()
    put = client.put(
        f"{base}/watch", json={"symbols": ["EURUSD.m", "XAUUSD.m", "USDJPY.m"]}, headers=headers
    )
    assert put.status_code == 200, put.text
    bridge.tick("EURUSD.m", "1.08012", "1.08020")
    bridge.tick("XAUUSD.m", "3665.50", "3665.76", digits=2)
    bridge.tick("USDJPY.m", "150.100", "150.115", digits=3)
    bridge.cycle()
    bridge.cycle()
    return bridge, base


def _place(client, headers, base, **body):
    return client.post(f"{base}/orders", json=body, headers=headers)


def _refused(answer, name):
    assert answer.status_code == 201, answer.text
    order = answer.json()
    assert order["status"] == "rejected", order
    failed = [c for c in order["checks"] if not c["ok"]]
    assert [c["name"] for c in failed] == [name], order["checks"]
    assert order["reason"].startswith(f"{name}:")
    return order


def _queued(answer):
    assert answer.status_code == 201, answer.text
    order = answer.json()
    assert order["status"] == "queued", order["reason"]
    return order


def _log(client, headers, base, **params):
    got = client.get(f"{base}/orders-log", params=params, headers=headers)
    assert got.status_code == 200, got.text
    return got.json()


def _one(client, headers, base, order_id):
    got = client.get(f"{base}/orders/{order_id}", headers=headers)
    assert got.status_code == 200, got.text
    return got.json()


def _risk(client, headers, base, **changes):
    got = client.put(f"{base}/risk", json=changes, headers=headers)
    assert got.status_code == 200, got.text
    return got.json()


def _shown(client, headers, base):
    listing = client.get(f"{API}/connections", headers=headers).json()["items"]
    return next(c for c in listing if base.endswith(c["id"]))


def _other_user(db):
    other = User(email="mt5-orders-other@example.com", password_hash="x")
    db.add(other)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(other.id)}"}


# ------------------------------------------------------------------ the happy path


def test_a_market_order_is_checked_queued_delivered_once_carried_out_and_reported(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    order = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    assert order["source"] == "manual" and order["comment"] == f"AB:{order['id'][:12]}"
    names = [c["name"] for c in order["checks"]]
    assert names[:5] == [
        "server_switch",
        "account_demo",
        "bridge_online",
        "terminal_trading_allowed",
        "bridge_trading_on",
    ]
    assert all(c["ok"] for c in order["checks"]) and "daily_loss_limit" in names

    clock.advance(milliseconds=250)
    reply = bridge.check_in().json()
    assert len(reply["orders"]) == 1
    sent = reply["orders"][0]
    assert sent["id"] == order["id"] and sent["comment"] == order["comment"]
    assert sent["volume"] == "0.01" and sent["sl"] == "1.07900" and sent["tp"] == "1.08300"
    assert sent["side"] == "buy" and sent["action"] == "market" and sent["price"] is None
    assert 4000 <= sent["expires_in_ms"] <= 4750
    assert _one(client, auth_headers, base, order["id"])["status"] == "sent"

    # delivered at most once: the next check-in does not carry it again
    assert bridge.check_in().json()["orders"] == []

    answered = bridge.carry_out(sent)
    assert answered.json() == {"ok": True, "status": "done", "repeat": False}
    done = _one(client, auth_headers, base, order["id"])
    assert done["status"] == "done" and done["finished_at"] is not None
    assert done["result"]["retcode"] == 10009 and done["result"]["message"] == "Request executed"
    assert done["result"]["price"] == "1.08020" and done["result"]["volume"] == "0.01"
    assert done["result"]["deal_ticket"] and done["result"]["order_ticket"]

    bridge.cycle()
    positions = client.get(f"{base}/positions", headers=auth_headers).json()["items"]
    assert [(p["symbol"], p["volume"], p["sl"], p["tp"]) for p in positions] == [
        ("EURUSD.m", "0.01", "1.07900", "1.08300")
    ]
    assert positions[0]["comment"] == order["comment"]


def test_the_connection_says_whether_orders_are_allowed_and_why_not(
    client, auth_headers, clock, monkeypatch, db
):
    bridge, base = _ready(client, auth_headers)
    off = _shown(client, auth_headers, base)
    assert off["orders_allowed"] is False and "MT5_ORDERS_ENABLED" in off["orders_note"]
    assert off["orders_enabled"] is False

    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)
    on = _shown(client, auth_headers, base)
    assert on["orders_allowed"] is True and on["kill_switch"] is False
    assert on["bridge_trading"]["allowed"] is True

    _risk(client, auth_headers, base, kill_switch=True)
    killed = _shown(client, auth_headers, base)
    assert killed["orders_allowed"] is False and "kill switch" in killed["orders_note"]
    _risk(client, auth_headers, base, kill_switch=False)

    clock.advance(seconds=11)
    gone = _shown(client, auth_headers, base)
    assert gone["state"] == "offline" and gone["orders_allowed"] is False
    assert "offline" in gone["orders_note"]


def test_a_new_connection_is_not_allowed_before_its_first_check_in(
    client, auth_headers, clock, switch_on
):
    made = client.post(f"{API}/connections", json={"label": "fresh"}, headers=auth_headers)
    shown = made.json()["connection"]
    assert shown["orders_allowed"] is False and "first check-in" in shown["orders_note"]


# ------------------------------------------------------------------ the demo checks and the switch


def test_the_server_switch_is_off_by_default_and_refuses_every_order(client, auth_headers, clock):
    assert get_settings().mt5_orders_enabled is False
    bridge, base = _ready(client, auth_headers)
    order = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "server_switch")
    assert "MT5_ORDERS_ENABLED" in order["reason"]
    assert bridge.check_in().json()["orders"] == []  # a refused order is never sent


@pytest.mark.parametrize("mode", ["contest", "real"])
def test_an_account_that_is_not_demo_still_reports_but_no_order_is_queued(
    client, auth_headers, clock, switch_on, mode
):
    bridge, base = _ready(client, auth_headers, trade_mode=mode)
    shown = _shown(client, auth_headers, base)
    assert shown["is_demo"] is False and shown["orders_allowed"] is False
    assert shown["account"]["trade_mode"] == mode and shown["state"] == "online"
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "account_demo")
    assert "never sent" in refused["reason"]
    assert [c["name"] for c in refused["checks"]] == ["server_switch", "account_demo"]
    assert bridge.check_in().json()["orders"] == []
    # nothing else works around it: every action is refused at the same check
    for body in (
        {"action": "close_position", "position_ticket": 5},
        {"action": "cancel_order", "order_ticket": 6},
        {"action": "modify_position", "position_ticket": 5, "sl": "1.07"},
    ):
        _refused(_place(client, auth_headers, base, **body), "account_demo")
    assert client.post(f"{base}/close-all", headers=auth_headers).json() == {"items": []}


def test_the_bridge_refuses_to_carry_out_an_order_on_an_account_that_is_not_demo(
    client, auth_headers, clock, switch_on
):
    """The second demo check lives in the bridge. The stand-in mirrors it, and the app records the
    refusal it reports (the real one is exercised on the terminal)."""
    bridge, base = _ready(client, auth_headers)
    order = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    bridge.trade_mode = "real"
    assert bridge.carry_out(sent).status_code == 200
    got = _one(client, auth_headers, base, order["id"])
    assert got["status"] == "rejected" and "not a demo account" in got["result"]["message"]
    assert bridge.positions == []


def test_the_bridge_refuses_when_its_trading_input_is_off_and_the_app_knows_it(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    bridge.trading_allowed = False
    bridge.carry_out(sent)
    assert _one(client, auth_headers, base, queued["id"])["status"] == "rejected"
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "bridge_trading_on")
    assert "InpAllowTrading" in refused["reason"]


# ------------------------------------------------------------------ every refusal in section C


def test_refused_when_the_bridge_has_not_checked_in_for_3_seconds(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    clock.advance(seconds=2.9)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    clock.advance(seconds=0.2)
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "bridge_online")


def test_refused_when_the_terminal_does_not_allow_trading(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    body = bridge.body()
    body["terminal"]["trade_allowed"] = False
    assert client.post("/api/v1/mt5/bridge/check-in", json=body).status_code == 200
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "terminal_trading_allowed")


def test_refused_when_the_kill_switch_is_on_but_closing_and_cancelling_still_work(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(41, "EURUSD.m", volume="0.01", comment="by hand")]
    bridge.orders = [pending(42, "EURUSD.m", volume="0.01")]
    bridge.cycle()
    _risk(client, auth_headers, base, kill_switch=True)
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "kill_switch")
    _refused(
        _place(
            client, auth_headers, base, **{**BUY_WITH_STOPS, "action": "limit", "price": "1.07"}
        ),
        "kill_switch",
    )
    assert _queued(_place(client, auth_headers, base, action="close_position", position_ticket=41))
    assert _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=42))


def test_refused_for_a_symbol_that_is_unknown_or_inactive_or_not_allowed(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _refused(
        _place(client, auth_headers, base, **{**BUY_WITH_STOPS, "symbol": "NOPE.m"}), "symbol_known"
    )
    _risk(client, auth_headers, base, allowed_symbols=["XAUUSD.m"])
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "symbol_allowed")
    _risk(client, auth_headers, base, allowed_symbols=None)
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))

    bridge.send_symbols([s for s in bridge.symbols if s["name"] != "EURUSD.m"])
    bridge.cycle()
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "symbol_known")


def test_the_default_allowed_symbols_are_the_watch_list(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    assert _risk(client, auth_headers, base)["effective_allowed_symbols"] == [
        "EURUSD.m",
        "XAUUSD.m",
        "USDJPY.m",
    ]
    client.put(f"{base}/watch", json={"symbols": ["XAUUSD.m"]}, headers=auth_headers)
    bridge.cycle()
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "symbol_allowed")


def test_refused_when_the_broker_does_not_allow_that_side_or_the_symbol_is_closed(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    eur = next(s for s in bridge.symbols if s["name"] == "EURUSD.m")
    eur["trade_mode"] = 1  # long only
    bridge.send_symbols()
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sell = {**BUY, "side": "sell", "sl": "1.08300", "tp": "1.07900"}
    _refused(_place(client, auth_headers, base, **sell), "symbol_tradable")
    eur["trade_mode"] = 3  # close only
    bridge.send_symbols()
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "symbol_tradable")


def test_refused_outside_the_symbols_trading_hours(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    clock.now = SATURDAY_NOON
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "trading_hours")
    assert "outside its trading hours" in refused["reason"]


def test_refused_when_the_price_is_older_than_3_seconds_or_missing(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    clock.advance(seconds=4)
    bridge.check_in(quotes=None)  # online, but the price was last reported 4 seconds ago
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "quote_fresh")
    bridge.check_in()  # a fresh report
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    client.put(f"{base}/watch", json={"symbols": ["XAUUSD.m"]}, headers=auth_headers)
    _risk(client, auth_headers, base, allowed_symbols=["EURUSD.m", "XAUUSD.m"])
    bridge.cycle()
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "quote_fresh")  # not watched


@pytest.mark.parametrize("volume", ["0.005", "0.015", "250", "0"])
def test_refused_when_the_volume_does_not_fit_minimum_maximum_and_step(
    client, auth_headers, clock, switch_on, volume
):
    bridge, base = _ready(client, auth_headers)
    answer = _place(client, auth_headers, base, **{**BUY_WITH_STOPS, "volume": volume})
    if volume == "0":
        assert answer.status_code == 422  # not a volume at all: refused before it is stored
    else:
        _refused(answer, "volume_valid")


def test_refused_over_the_largest_lots_per_order_and_the_bridges_own_limit(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    over = {**BUY_WITH_STOPS, "volume": "0.11"}
    refused = _refused(_place(client, auth_headers, base, **over), "max_lots_per_order")
    assert "0.11 lots is over the limit of 0.1 per order" in refused["reason"]
    # raising the app's limit does not raise the bridge's own: that one is a hard input
    _risk(client, auth_headers, base, max_lots_per_order="0.50", max_total_lots="5")
    _refused(_place(client, auth_headers, base, **over), "bridge_max_lots")


def test_refused_over_the_largest_open_positions_counting_orders_on_their_way(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, max_open_positions=2)
    bridge.positions = [position(1, "EURUSD.m", volume="0.01")]
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))  # now 2 counting this one
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "max_open_positions")
    assert "2 positions and orders are open or waiting; the limit is 2" in refused["reason"]


def test_refused_over_the_largest_total_lots_counting_pending_orders_too(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, max_open_positions=10)
    bridge.positions = [position(1, volume="0.10"), position(2, volume="0.10")]
    bridge.orders = [pending(3, volume="0.10")]
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "max_total_lots")
    assert "0.3 lots are open or waiting" in refused["reason"]
    _risk(client, auth_headers, base, max_total_lots="0.31")
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "max_total_lots")


def test_refused_without_a_stop_loss_when_one_is_required(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    _refused(_place(client, auth_headers, base, **BUY), "stop_required")
    _refused(_place(client, auth_headers, base, **{**BUY, "tp": "1.09"}), "stop_required")
    _risk(client, auth_headers, base, require_stop=False)
    assert _queued(_place(client, auth_headers, base, **BUY))


@pytest.mark.parametrize(
    ("side", "sl", "tp", "check"),
    [
        ("buy", "1.08500", "1.09", "stop_loss_side"),  # a buy's stop is below the price
        ("buy", "1.07900", "1.07", "take_profit_side"),
        ("sell", "1.07900", "1.07", "stop_loss_side"),
        ("sell", "1.08300", "1.09", "take_profit_side"),
        ("buy", "1.08012", "1.09", "stop_loss_side"),  # on the price: not away from it
        ("buy", "1.07900", "1.0801234", "price_digits"),
    ],
)
def test_refused_when_stops_are_on_the_wrong_side_or_have_too_many_decimals(
    client, auth_headers, clock, switch_on, side, sl, tp, check
):
    bridge, base = _ready(client, auth_headers)
    _refused(_place(client, auth_headers, base, **{**BUY, "side": side, "sl": sl, "tp": tp}), check)


def test_refused_when_a_stop_is_closer_than_the_brokers_stops_level(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    next(s for s in bridge.symbols if s["name"] == "EURUSD.m")["stops_level"] = 50
    bridge.send_symbols()
    refused = _refused(
        _place(client, auth_headers, base, **{**BUY, "sl": "1.07990"}), "stop_loss_side"
    )
    assert "at least 0.0005 away" in refused["reason"]
    assert _queued(_place(client, auth_headers, base, **{**BUY, "sl": "1.07950"}))


@pytest.mark.parametrize(
    ("action", "side", "price", "ok"),
    [
        ("limit", "buy", "1.07000", True),
        ("limit", "buy", "1.09000", False),  # a buy limit is below the market
        ("limit", "sell", "1.09000", True),
        ("limit", "sell", "1.07000", False),
        ("stop", "buy", "1.09000", True),
        ("stop", "buy", "1.07000", False),
        ("stop", "sell", "1.07000", True),
        ("stop", "sell", "1.09000", False),
    ],
)
def test_limit_and_stop_prices_must_be_on_the_right_side_of_the_market(
    client, auth_headers, clock, switch_on, action, side, price, ok
):
    bridge, base = _ready(client, auth_headers)
    sl = "1.05000" if side == "buy" else "1.12000"
    answer = _place(
        client,
        auth_headers,
        base,
        action=action,
        symbol="EURUSD.m",
        side=side,
        volume="0.01",
        price=price,
        sl=sl,
    )
    if ok:
        assert _queued(answer)["price"] == price
    else:
        _refused(answer, "pending_price_side")


def test_refused_when_the_daily_loss_limit_is_reached_default_is_2_percent(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    settings = _risk(client, auth_headers, base)
    assert settings["effective_daily_loss_limit"] == "200.00" and settings["daily_loss_is_default"]
    assert (
        settings["day_start_balance"] == "10000.000000"
        or settings["day_start_balance"] == "10000.00"
    )
    bridge.balance = "9810.00"  # down 190
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.balance = "9800.00"  # down 200: reached
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "daily_loss_limit")
    assert "reached" in refused["reason"]
    # closing still works when the limit is reached
    bridge.positions = [position(7, volume="0.01")]
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, action="close_position", position_ticket=7))
    # a limit that is set replaces the default
    _risk(client, auth_headers, base, daily_loss_limit="500")
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))


def test_the_daily_loss_is_measured_from_the_first_check_in_of_the_utc_day(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.balance = "9000.00"
    bridge.cycle()
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "daily_loss_limit")
    clock.now = datetime(2026, 12, 8, 0, 5, tzinfo=UTC)  # a new UTC day: 9000 is the new start
    bridge.cycle()
    assert _risk(client, auth_headers, base)["day_start_balance"].startswith("9000")
    assert _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))


def test_changing_closing_and_cancelling_need_the_position_or_order_to_exist(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _refused(
        _place(client, auth_headers, base, action="close_position", position_ticket=99),
        "position_exists",
    )
    _refused(
        _place(client, auth_headers, base, action="modify_position", position_ticket=99, sl="1.07"),
        "position_exists",
    )
    _refused(
        _place(client, auth_headers, base, action="cancel_order", order_ticket=99), "order_exists"
    )
    _refused(
        _place(client, auth_headers, base, action="modify_order", order_ticket=99, price="1.07"),
        "order_exists",
    )


def test_only_one_order_for_a_position_or_pending_order_at_a_time(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(41, volume="0.02")]
    bridge.orders = [pending(42, volume="0.01")]
    bridge.cycle()
    assert _queued(_place(client, auth_headers, base, action="close_position", position_ticket=41))
    _refused(
        _place(client, auth_headers, base, action="close_position", position_ticket=41),
        "no_duplicate",
    )
    _refused(
        _place(client, auth_headers, base, action="modify_position", position_ticket=41, sl="1.07"),
        "no_duplicate",
    )
    assert _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=42))
    _refused(
        _place(client, auth_headers, base, action="cancel_order", order_ticket=42), "no_duplicate"
    )


def test_malformed_requests_are_422_and_not_stored(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    for body in (
        {**BUY_WITH_STOPS, "volume": 0.01},  # a number, not a string
        {**BUY_WITH_STOPS, "sl": 1.079},
        {**BUY_WITH_STOPS, "volume": "abc"},
        {**BUY_WITH_STOPS, "volume": "1" * 40},
        {**BUY_WITH_STOPS, "side": "up"},
        {**BUY_WITH_STOPS, "action": "teleport"},
        {**BUY_WITH_STOPS, "price": "1.08"},  # a market order has no price
        {**BUY_WITH_STOPS, "extra": 1},
        {**BUY_WITH_STOPS, "deviation_points": 100000},
        {"action": "market", "symbol": "EURUSD.m", "volume": "0.01"},  # no side
        {"action": "limit", "symbol": "EURUSD.m", "side": "buy", "volume": "0.01"},  # no price
        {"action": "modify_position", "position_ticket": 1},  # nothing to change
        {"action": "close_position"},
        {"action": "cancel_order", "order_ticket": 1, "volume": "0.01"},
    ):
        assert _place(client, auth_headers, base, **body).status_code == 422, body
    assert _log(client, auth_headers, base)["total"] == 0


# ------------------------------------------------------------------ delivery, results, expiry


def test_an_order_is_handed_out_at_most_once_even_when_two_check_ins_race(
    client, auth_headers, clock, switch_on, db
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    row = db.scalar(select(Mt5Connection))
    db.refresh(row)
    first = order_flow.hand_out(db, row, clock.now)
    second = order_flow.hand_out(db, row, clock.now)
    assert [o["id"] for o in first] == [queued["id"]] and second == []
    assert bridge.check_in().json()["orders"] == []


def test_a_result_is_idempotent_on_the_order_id(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    first = bridge.carry_out(sent)
    assert first.json()["repeat"] is False
    before = _one(client, auth_headers, base, queued["id"])
    again = bridge.report(queued["id"], "rejected", "a different story", retcode=10013)
    assert again.status_code == 200 and again.json() == {
        "ok": True,
        "status": "done",
        "repeat": True,
    }
    assert _one(client, auth_headers, base, queued["id"]) == before


def test_results_for_unknown_or_unsent_orders_and_bad_outcomes_are_refused(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    assert bridge.report("f" * 32, "done", "x").status_code == 404
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    unsent = bridge.report(queued["id"], "done", "x")
    assert unsent.status_code == 409 and unsent.json()["error"]["code"] == "MT5_ORDER_NOT_SENT"
    bridge.check_in()
    # A result that cannot be read is kept (trimmed) and answered, so the bridge stops sending it.
    unreadable = bridge.report(queued["id"], "maybe", "x")
    assert unreadable.status_code == 200 and unreadable.json()["status"] == "unknown"
    other = FakeBridge(client, "x" * 30)
    assert other.report(queued["id"], "done", "x").status_code == 401


def test_a_result_for_another_connections_order_is_not_found(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.check_in()
    made = client.post(f"{API}/connections", json={"label": "second"}, headers=auth_headers)
    second = FakeBridge(client, made.json()["token"])
    assert second.report(queued["id"], "done", "x").status_code == 404


def test_an_order_the_bridge_finds_expired_is_dropped_and_reported(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    bridge.carry_out(sent, late_ms=6000)
    got = _one(client, auth_headers, base, queued["id"])
    assert got["status"] == "expired" and "expired" in got["result"]["message"]
    assert bridge.positions == []


def test_a_queued_order_nobody_collected_expires_after_5_seconds(
    client, auth_headers, clock, switch_on, db
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    assert queued["expires_at"] == (clock.now + timedelta(seconds=5)).isoformat()
    # the bridge checked in after the order was made, but the order was not handed out in time
    row = db.scalar(select(Mt5Connection))
    row.last_seen_at = clock.now + timedelta(milliseconds=100)
    db.commit()
    clock.advance(seconds=5)
    got = _log(client, auth_headers, base)["items"][0]
    assert got["status"] == "expired" and "not sent" in got["reason"]
    assert got["sent_at"] is None


def test_orders_queued_while_the_bridge_was_offline_are_cancelled_never_replayed(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    first = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    clock.advance(seconds=20)  # the bridge went away
    reply = bridge.check_in().json()
    assert reply["orders"] == []
    got = _one(client, auth_headers, base, first["id"])
    assert got["status"] == "cancelled" and "offline" in got["reason"]
    assert bridge.check_in().json()["orders"] == []
    assert bridge.positions == []


def test_a_queued_order_is_cancelled_in_the_log_when_the_bridge_stays_away(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    clock.advance(seconds=6)  # no check-in at all
    got = _one(client, auth_headers, base, queued["id"])
    assert got["status"] == "cancelled" and "offline" in got["reason"]


def test_no_result_in_10_seconds_makes_an_order_unknown_and_a_later_check_in_settles_it(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    bridge.carry_out(sent, answer=False)  # carried out at the broker, but the report is lost
    clock.advance(seconds=9)
    assert _one(client, auth_headers, base, queued["id"])["status"] == "sent"
    clock.advance(seconds=2)
    unknown = _one(client, auth_headers, base, queued["id"])
    assert unknown["status"] == "unknown" and unknown["finished_at"] is None

    reply = bridge.cycle()  # shows the position (with the order's tag) and the new deal
    assert reply["orders"] == []  # never sent again
    bridge.cycle()
    settled = _one(client, auth_headers, base, queued["id"])
    assert settled["status"] == "done" and "tag" in settled["reason"]
    assert settled["result"]["price"] == "1.08020"
    assert bridge.check_in().json()["orders"] == []
    assert len(bridge.positions) == 1  # carried out once


def test_an_unknown_order_with_no_trace_after_a_minute_is_marked_not_carried_out(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.check_in()  # handed out, never carried out, never answered
    clock.advance(seconds=11)
    bridge.cycle()
    assert _one(client, auth_headers, base, queued["id"])["status"] == "unknown"
    clock.advance(seconds=55)
    bridge.cycle()
    gone = _one(client, auth_headers, base, queued["id"])
    assert gone["status"] == "expired" and "not carried out" in gone["reason"]
    assert bridge.check_in().json()["orders"] == []


def test_an_unknown_modify_is_settled_from_the_state_it_should_have_produced(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(41, volume="0.01", sl="1.07500", tp="0")]
    bridge.cycle()
    queued = _queued(
        _place(
            client, auth_headers, base, action="modify_position", position_ticket=41, sl="1.07600"
        )
    )
    sent = bridge.check_in().json()["orders"][0]
    bridge.carry_out(sent, answer=False)
    clock.advance(seconds=11)
    bridge.cycle()
    bridge.cycle()
    assert _one(client, auth_headers, base, queued["id"])["status"] == "done"


def test_a_late_result_settles_an_unknown_order(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    clock.advance(seconds=11)
    assert _log(client, auth_headers, base)["items"][0]["status"] == "unknown"
    bridge.carry_out(sent)
    assert _one(client, auth_headers, base, queued["id"])["status"] == "done"


# ------------------------------------------------------------------ simultaneous orders


def test_two_orders_arriving_together_cannot_both_pass_a_limit(
    client, auth_headers, clock, switch_on, session_factory, monkeypatch
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, max_open_positions=1)
    connection_id = base.rsplit("/", 1)[1]
    original = order_flow._Checker._exposure

    def slow(self):
        counted = original(self)
        time.sleep(0.25)  # long enough for the other request to run its own count
        return counted

    monkeypatch.setattr(order_flow._Checker, "_exposure", slow)
    request = order_flow.OrderRequest(
        action="market", symbol="EURUSD.m", side="buy", volume=Decimal("0.01"), sl=Decimal("1.079")
    )
    sessions = [session_factory() for _ in range(2)]
    rows = [s.get(Mt5Connection, connection_id) for s in sessions]
    outcomes: list[str] = []

    def go(session, row):
        outcomes.append(order_flow.place(session, row, request, clock.now).status)

    threads = [
        threading.Thread(target=go, args=(s, r)) for s, r in zip(sessions, rows, strict=True)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for s in sessions:
        s.close()
    assert sorted(outcomes) == ["queued", "rejected"]


def test_the_second_order_sees_the_first_one_still_on_its_way(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, max_total_lots="0.10")
    assert _queued(_place(client, auth_headers, base, **{**BUY_WITH_STOPS, "volume": "0.10"}))
    _refused(_place(client, auth_headers, base, **BUY_WITH_STOPS), "max_total_lots")


# ------------------------------------------------------------------ the other actions


def test_modify_the_stops_of_a_position(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.cycle()
    bridge.cycle()
    ticket = bridge.positions[0]["ticket"]
    same = _place(
        client, auth_headers, base, action="modify_position", position_ticket=ticket, sl="1.07900"
    )
    _refused(same, "changes_something")
    removed = _place(
        client, auth_headers, base, action="modify_position", position_ticket=ticket, sl="0"
    )
    _refused(removed, "stop_required")
    wrong = _place(
        client, auth_headers, base, action="modify_position", position_ticket=ticket, sl="1.09"
    )
    _refused(wrong, "stop_loss_side")
    order = _queued(
        _place(
            client,
            auth_headers,
            base,
            action="modify_position",
            position_ticket=ticket,
            sl="1.07950",
        )
    )
    assert order["sl"] == "1.07950" and order["tp"] == "1.08300"  # the take profit is kept
    bridge.cycle()
    assert bridge.positions[0]["sl"] == "1.07950" and bridge.positions[0]["tp"] == "1.08300"
    assert _one(client, auth_headers, base, order["id"])["status"] == "done"


def test_partial_close_then_close_the_rest(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(41, "EURUSD.m", volume="0.02", comment="by hand")]
    bridge.cycle()
    half = _queued(
        _place(
            client, auth_headers, base, action="close_position", position_ticket=41, volume="0.01"
        )
    )
    assert half["side"] == "sell" and half["volume"] == "0.01" and half["symbol"] == "EURUSD.m"
    bridge.cycle()
    assert [p["volume"] for p in bridge.positions] == ["0.01"]
    bridge.cycle()  # the app now sees the smaller position
    assert _one(client, auth_headers, base, half["id"])["result"]["volume"] == "0.01"
    _refused(
        _place(
            client, auth_headers, base, action="close_position", position_ticket=41, volume="0.02"
        ),
        "close_volume",
    )
    rest = _queued(_place(client, auth_headers, base, action="close_position", position_ticket=41))
    assert rest["volume"] == "0.01"
    bridge.cycle()
    assert bridge.positions == []


def test_a_partial_close_must_fit_the_step_and_leave_a_valid_rest(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    bridge.positions = [position(41, "EURUSD.m", volume="0.02")]
    bridge.cycle()
    _refused(
        _place(
            client, auth_headers, base, action="close_position", position_ticket=41, volume="0.015"
        ),
        "close_volume",
    )
    _refused(
        _place(
            client, auth_headers, base, action="close_position", position_ticket=41, volume="0.005"
        ),
        "close_volume",
    )


def test_place_modify_and_cancel_a_pending_order(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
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
    ticket = bridge.orders[0]["ticket"]
    assert bridge.orders[0]["type"] == "buy_limit" and bridge.orders[0]["price"] == "1.07500"
    assert _one(client, auth_headers, base, placed["id"])["result"]["order_ticket"] == ticket
    _refused(
        _place(
            client, auth_headers, base, action="modify_order", order_ticket=ticket, price="1.09"
        ),
        "pending_price_side",
    )
    moved = _queued(
        _place(
            client, auth_headers, base, action="modify_order", order_ticket=ticket, price="1.07400"
        )
    )
    assert moved["sl"] == "1.07000" and moved["volume"] == "0.01"
    bridge.cycle()
    assert bridge.orders[0]["price"] == "1.07400"
    cancel = _queued(_place(client, auth_headers, base, action="cancel_order", order_ticket=ticket))
    bridge.cycle()
    assert bridge.orders == []
    assert _one(client, auth_headers, base, cancel["id"])["status"] == "done"


def test_close_all_makes_one_close_order_per_open_position(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    assert client.post(f"{base}/close-all", headers=auth_headers).json() == {"items": []}
    bridge.positions = [
        position(41, "EURUSD.m", volume="0.02"),
        position(42, "XAUUSD.m", volume="0.01", side="sell"),
    ]
    bridge.cycle()
    done = client.post(f"{base}/close-all", headers=auth_headers)
    assert done.status_code == 201
    items = done.json()["items"]
    assert [
        (o["action"], o["position_ticket"], o["side"], o["volume"], o["status"]) for o in items
    ] == [
        ("close_position", 41, "sell", "0.02", "queued"),
        ("close_position", 42, "buy", "0.01", "queued"),
    ]
    assert len(bridge.check_in().json()["orders"]) == 2
    again = client.post(f"{base}/close-all", headers=auth_headers).json()["items"]
    assert [o["status"] for o in again] == ["rejected", "rejected"]


# ------------------------------------------------------------------ formatting and storage


def test_money_prices_and_volumes_are_strings_formatted_with_the_symbols_digits(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, require_stop=False)
    gold = _queued(
        _place(
            client,
            auth_headers,
            base,
            action="market",
            symbol="XAUUSD.m",
            side="buy",
            volume="0.01",
            sl="3600",
            tp="3700.5",
        )
    )
    yen = _queued(
        _place(
            client,
            auth_headers,
            base,
            action="market",
            symbol="USDJPY.m",
            side="sell",
            volume="0.02",
            sl="151",
            tp="149.5",
        )
    )
    assert (gold["sl"], gold["tp"]) == ("3600.00", "3700.50")
    assert (yen["sl"], yen["tp"]) == ("151.000", "149.500")
    sent = {o["symbol"]: o for o in bridge.check_in().json()["orders"]}
    assert sent["XAUUSD.m"]["sl"] == "3600.00" and sent["XAUUSD.m"]["tp"] == "3700.50"
    assert sent["USDJPY.m"]["sl"] == "151.000" and sent["USDJPY.m"]["volume"] == "0.02"
    for order in sent.values():
        for key in ("volume", "price", "sl", "tp"):
            assert order[key] is None or isinstance(order[key], str)
    stored = _log(client, auth_headers, base)["items"][0]
    assert isinstance(stored["volume"], str) and isinstance(stored["sl"], str)


def test_a_finished_order_is_never_edited(client, auth_headers, clock, switch_on, db):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.cycle()
    refused = _refused(_place(client, auth_headers, base, **BUY), "stop_required")
    for order_id in (queued["id"], refused["id"]):
        row = db.get(Mt5Order, order_id)
        db.refresh(row)
        assert row.status in ("done", "rejected")
        row.reason = "changed"
        with pytest.raises(ValueError, match="never edited"):
            db.flush()
        db.rollback()


def test_the_log_filters_by_status_symbol_action_and_time_and_pages(
    client, auth_headers, clock, switch_on
):
    bridge, base = _ready(client, auth_headers)
    _risk(client, auth_headers, base, max_open_positions=10, max_total_lots="5")
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    clock.advance(minutes=1)
    bridge.check_in()
    _refused(_place(client, auth_headers, base, **BUY), "stop_required")
    clock.advance(seconds=1)
    bridge.check_in()
    _queued(
        _place(
            client,
            auth_headers,
            base,
            action="market",
            symbol="XAUUSD.m",
            side="buy",
            volume="0.01",
            sl="3600",
        )
    )
    everything = _log(client, auth_headers, base)
    assert everything["total"] == 3 and len(everything["items"]) == 3
    assert everything["items"][0]["symbol"] == "XAUUSD.m"  # newest first
    assert _log(client, auth_headers, base, status="rejected")["total"] == 1
    assert _log(client, auth_headers, base, symbol="XAUUSD.m")["total"] == 1
    assert _log(client, auth_headers, base, action="limit")["total"] == 0
    assert len(_log(client, auth_headers, base, limit=1, offset=1)["items"]) == 1
    later = (MONDAY_NOON + timedelta(seconds=30)).isoformat()
    assert _log(client, auth_headers, base, **{"from": later})["total"] == 2
    assert (
        client.get(f"{base}/orders-log", params={"limit": 500}, headers=auth_headers).status_code
        == 422
    )


def test_every_check_that_ran_is_stored_with_its_outcome(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    order = _refused(
        _place(client, auth_headers, base, **{**BUY_WITH_STOPS, "volume": "0.11"}),
        "max_lots_per_order",
    )
    ran = [c["name"] for c in order["checks"]]
    assert ran[-1] == "max_lots_per_order" and "volume_valid" in ran and "quote_fresh" in ran
    assert all(isinstance(c["ok"], bool) and c["detail"] for c in order["checks"])


# ------------------------------------------------------------------ risk settings


def test_risk_defaults_and_changes(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    got = client.get(f"{base}/risk", headers=auth_headers).json()
    assert (got["max_lots_per_order"], got["max_open_positions"], got["max_total_lots"]) == (
        "0.1",
        3,
        "0.3",
    )
    assert got["require_stop"] is True and got["kill_switch"] is False
    assert got["allowed_symbols"] is None and got["daily_loss_limit"] is None
    assert got["effective_daily_loss_limit"] == "200.00"
    changed = _risk(
        client,
        auth_headers,
        base,
        max_lots_per_order="0.05",
        max_open_positions=2,
        max_total_lots="0.2",
        daily_loss_limit="123.45",
        require_stop=False,
        kill_switch=True,
        allowed_symbols=["EURUSD.m", "EURUSD.m"],
    )
    assert changed["max_lots_per_order"] == "0.05" and changed["max_open_positions"] == 2
    assert (
        changed["daily_loss_limit"] == "123.45"
        and changed["effective_daily_loss_limit"] == "123.45"
    )
    assert changed["allowed_symbols"] == ["EURUSD.m"] and changed["kill_switch"] is True
    assert changed["updated_at"] is not None
    kept = _risk(client, auth_headers, base, kill_switch=False)  # a field left out stays
    assert kept["max_lots_per_order"] == "0.05"
    reset = _risk(client, auth_headers, base, daily_loss_limit=None, allowed_symbols=None)
    assert reset["daily_loss_is_default"] is True and reset["allowed_symbols"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"max_lots_per_order": 0.1},
        {"max_lots_per_order": "0"},
        {"max_lots_per_order": "-1"},
        {"max_lots_per_order": "5000"},
        {"max_lots_per_order": "abc"},
        {"max_open_positions": 0},
        {"max_open_positions": 1000},
        {"max_open_positions": True},
        {"daily_loss_limit": "0"},
        {"kill_switch": "yes"},
        {"require_stop": 1},
        {"allowed_symbols": ["NOPE.m"]},
        {"allowed_symbols": "EURUSD.m"},
        {"unknown": 1},
    ],
)
def test_risk_settings_are_validated(client, auth_headers, clock, switch_on, body):
    bridge, base = _ready(client, auth_headers)
    assert client.put(f"{base}/risk", json=body, headers=auth_headers).status_code == 422


# ------------------------------------------------------------------ ownership and logs


def test_another_users_connection_is_not_found_for_every_order_route(
    client, auth_headers, clock, switch_on, db
):
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    other = _other_user(db)
    assert client.post(f"{base}/orders", json=BUY_WITH_STOPS, headers=other).status_code == 404
    assert client.get(f"{base}/orders-log", headers=other).status_code == 404
    assert client.get(f"{base}/orders/{queued['id']}", headers=other).status_code == 404
    assert client.post(f"{base}/close-all", headers=other).status_code == 404
    assert client.get(f"{base}/risk", headers=other).status_code == 404
    assert client.put(f"{base}/risk", json={"kill_switch": True}, headers=other).status_code == 404
    # and nothing was changed by those attempts
    assert _risk(client, auth_headers, base)["kill_switch"] is False
    assert client.get(f"{base}/orders/{'0' * 32}", headers=auth_headers).status_code == 404
    assert client.post(f"{base}/orders", json=BUY_WITH_STOPS).status_code == 401


def test_the_token_never_reaches_the_logs(client, auth_headers, clock, switch_on, caplog):
    caplog.set_level(logging.DEBUG)
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.cycle()
    bridge.cycle()
    bridge.report("f" * 32, "done", "x")  # a refused call also logs nothing sensitive
    FakeBridge(client, "wrong-" + bridge.token[:10] + "x" * 20).check_in()
    assert bridge.token not in caplog.text
    assert bridge.token not in "".join(r.getMessage() for r in caplog.records)


def test_deleting_a_connection_removes_its_orders(client, auth_headers, clock, switch_on, db):
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    assert db.scalar(select(Mt5Order.id)) is not None
    assert client.delete(base, headers=auth_headers).status_code == 204
    db.expire_all()
    assert db.scalar(select(Mt5Order.id)) is None
