"""MT5 bridge, step 0 (docs/29): pairing, check-in, status. No order is ever queued."""

from __future__ import annotations

import copy
import logging
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.core.time import now_utc
from app.db.models import Mt5Connection, User
from app.mt5 import service
from tests.mt5_fake_bridge import CHECK_IN, FakeBridge

API = "/api/v1/mt5"


@pytest.fixture(autouse=True)
def no_spacing(monkeypatch):
    """Tests call faster than a real bridge; the spacing rule has its own test."""
    monkeypatch.setattr(service, "MIN_INTERVAL", timedelta(0))


def _connect(client, headers, label="Vantage demo"):
    made = client.post(f"{API}/connections", json={"label": label}, headers=headers)
    assert made.status_code == 201, made.text
    return made.json()


def _listed(client, headers):
    return client.get(f"{API}/connections", headers=headers).json()["items"]


def test_a_new_connection_gives_a_token_once_and_stores_only_its_hash(client, auth_headers, db):
    body = _connect(client, auth_headers)
    token = body["token"]
    assert len(token) >= 40 and body["connection"]["state"] == "never_seen"
    assert body["connection"]["is_demo"] is None and body["connection"]["orders_allowed"] is False
    row = db.scalars(select(Mt5Connection)).one()
    assert row.token_hash == service.hash_token(token) and token not in row.token_hash
    listed = client.get(f"{API}/connections", headers=auth_headers)
    assert token not in listed.text and "token" not in listed.json()["items"][0]


def test_the_bridge_checks_in_and_the_app_shows_the_demo_account(client, auth_headers):
    made = _connect(client, auth_headers)
    bridge = FakeBridge(client, made["token"])
    answer = bridge.check_in()
    assert answer.status_code == 200, answer.text
    assert answer.json()["ok"] is True and answer.json()["orders"] == []
    assert answer.json()["connection_id"] == made["connection"]["id"]

    (shown,) = _listed(client, auth_headers)
    assert shown["state"] == "online" and shown["is_demo"] is True
    assert shown["bridge_version"] == "0.4.0"
    assert shown["account"] == {
        "login": "51234567",
        "server": "VantageInternational-Demo",
        "name": "Demo Trader",
        "currency": "USD",
        "trade_mode": "demo",
        "leverage": 500,
        "balance": "10000.00",
        "equity": "10000.00",
        "margin_mode": "hedging",
    }
    assert shown["quote"] == {
        "symbol": "EURUSD",
        "bid": "1.08012",
        "ask": "1.08020",
        "time_msc": 1795850000000,
        "digits": 5,
    }
    assert shown["terminal"]["connected"] is True and shown["orders_allowed"] is False

    bridge.bid, bridge.ask = "1.08030", "1.08041"
    assert bridge.check_in().status_code == 200
    assert _listed(client, auth_headers)[0]["quote"]["bid"] == "1.08030"


def test_a_real_account_is_shown_as_not_demo_and_orders_stay_off(client, auth_headers):
    made = _connect(client, auth_headers)
    assert FakeBridge(client, made["token"], trade_mode="real").check_in().status_code == 200
    (shown,) = _listed(client, auth_headers)
    assert shown["is_demo"] is False and shown["orders_allowed"] is False
    assert "not a demo account" in shown["orders_note"]


def test_a_contest_account_is_flagged_as_not_demo_and_orders_stay_off(client, auth_headers):
    made = _connect(client, auth_headers)
    assert FakeBridge(client, made["token"], trade_mode="contest").check_in().status_code == 200
    (shown,) = _listed(client, auth_headers)
    assert shown["account"]["trade_mode"] == "contest"
    assert shown["is_demo"] is False and shown["orders_allowed"] is False
    assert "not a demo account" in shown["orders_note"]


def test_an_unknown_or_rotated_token_is_refused_without_saying_why(client, auth_headers):
    made = _connect(client, auth_headers)
    stranger = FakeBridge(client, "x" * 43).check_in()
    assert stranger.status_code == 401 and stranger.json()["error"]["code"] == "MT5_BRIDGE_UNKNOWN"
    connection_id = made["connection"]["id"]
    rotated = client.post(f"{API}/connections/{connection_id}/token", headers=auth_headers)
    new_token = rotated.json()["token"]
    assert new_token != made["token"]
    assert FakeBridge(client, made["token"]).check_in().status_code == 401
    assert FakeBridge(client, new_token).check_in().status_code == 200
    assert (
        client.delete(f"{API}/connections/{connection_id}", headers=auth_headers).status_code == 204
    )
    assert FakeBridge(client, new_token).check_in().status_code == 401
    assert _listed(client, auth_headers) == []


def _with(body: dict, path: str, value) -> dict:
    out = copy.deepcopy(body)
    section, key = path.split(".")
    out[section][key] = value
    return out


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("account.balance", 10000.5),  # money must be a string
        ("account.balance", "ten"),
        ("account.balance", "NaN"),
        ("account.trade_mode", "live"),
        ("account.leverage", "500"),
        ("account.leverage", True),
        ("account.currency", "DOLLARS"),
        ("account.login", "abc"),
        ("terminal.connected", "yes"),
        ("terminal.build", -1),
        ("quote.bid", 1.08),
        ("quote.bid", "0"),
        ("quote.ask", "1.07000"),  # below the bid
        ("quote.digits", 12),
        ("quote.symbol", ""),
        ("quote.time_msc", "now"),
    ],
)
def test_a_malformed_report_is_refused_and_nothing_is_stored(client, auth_headers, path, value):
    made = _connect(client, auth_headers)
    bridge = FakeBridge(client, made["token"])
    refused = client.post(CHECK_IN, json=_with(bridge.body(), path, value))
    assert refused.status_code == 422, refused.text
    (shown,) = _listed(client, auth_headers)
    assert shown["state"] == "never_seen" and shown["account"] is None


def test_missing_parts_and_a_short_token_are_refused(client, auth_headers):
    made = _connect(client, auth_headers)
    body = FakeBridge(client, made["token"]).body()
    for missing in ("token", "terminal", "account"):
        assert (
            client.post(CHECK_IN, json={k: v for k, v in body.items() if k != missing}).status_code
            == 422
        )
    assert client.post(CHECK_IN, json={**body, "token": "short"}).status_code == 422
    no_quote = client.post(CHECK_IN, json={k: v for k, v in body.items() if k != "quote"})
    assert no_quote.status_code == 200  # a closed market has no price; the account still reports
    assert _listed(client, auth_headers)[0]["quote"] is None


def test_outside_text_is_stored_as_plain_text_and_cut_to_length(client, auth_headers):
    made = _connect(client, auth_headers)
    bridge = FakeBridge(client, made["token"])
    body = _with(bridge.body(), "account.server", "<script>alert(1)</script>\n" + "x" * 200)
    body = _with(body, "terminal.company", "Evil\x00Corp\tLtd")
    assert client.post(CHECK_IN, json=body).status_code == 200
    (shown,) = _listed(client, auth_headers)
    assert len(shown["account"]["server"]) <= 80 and "\n" not in shown["account"]["server"]
    assert shown["account"]["server"].startswith("<script>alert(1)</script>")  # kept, as text
    assert shown["terminal"]["company"] == "EvilCorpLtd"


def test_a_connection_goes_offline_when_the_bridge_stops(client, auth_headers, db):
    made = _connect(client, auth_headers)
    assert FakeBridge(client, made["token"]).check_in().status_code == 200
    row = db.scalars(select(Mt5Connection)).one()
    now = now_utc()
    assert service.state_of(row, now) == "online"
    assert service.state_of(row, now + timedelta(seconds=9)) == "online"
    assert service.state_of(row, now + timedelta(seconds=11)) == "offline"
    assert service.to_public(row, now + timedelta(minutes=5))["state"] == "offline"


def test_a_bridge_calling_too_often_is_refused(client, auth_headers, monkeypatch):
    monkeypatch.setattr(service, "MIN_INTERVAL", timedelta(seconds=30))
    made = _connect(client, auth_headers)
    bridge = FakeBridge(client, made["token"])
    assert bridge.check_in().status_code == 200
    again = bridge.check_in()
    assert again.status_code == 429 and again.json()["error"]["code"] == "MT5_BRIDGE_TOO_FAST"


def test_connections_belong_to_one_user_and_labels_are_unique(client, auth_headers, db):
    made = _connect(client, auth_headers)
    other = User(email="mt5-other@example.com", password_hash="x")
    db.add(other)
    db.commit()
    theirs = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    connection_id = made["connection"]["id"]
    assert _listed(client, theirs) == []
    assert client.delete(f"{API}/connections/{connection_id}", headers=theirs).status_code == 404
    assert (
        client.post(f"{API}/connections/{connection_id}/token", headers=theirs).status_code == 404
    )
    assert (
        _connect(client, theirs, "Vantage demo")["connection"]["id"] != connection_id
    )  # their own
    duplicate = client.post(
        f"{API}/connections", json={"label": "Vantage demo"}, headers=auth_headers
    )
    assert duplicate.status_code == 422
    for i in range(service.MAX_CONNECTIONS - 1):
        _connect(client, auth_headers, f"extra {i}")
    full = client.post(f"{API}/connections", json={"label": "one too many"}, headers=auth_headers)
    assert full.status_code == 422 and "at most" in full.text
    assert client.get(f"{API}/connections").status_code in (401, 403)


def test_the_token_never_reaches_a_log_line(client, auth_headers, caplog):
    made = _connect(client, auth_headers)
    with caplog.at_level(logging.DEBUG):
        assert FakeBridge(client, made["token"]).check_in().status_code == 200
        assert FakeBridge(client, "y" * 43).check_in().status_code == 401
    assert made["token"] not in caplog.text and "y" * 43 not in caplog.text
