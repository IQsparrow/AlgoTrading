"""Broker framework (D90, D91): catalogue, saved connections, encryption, ownership, live choice."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.brokers import crypto, registry, service
from app.brokers.contract import BrokerCredentials, Capability
from app.core.config import Settings, get_settings
from app.core.security import create_access_token
from app.db.models import BrokerConnection, User
from app.live import runtime as live_runtime

VALUES = {"api_key": "KEY-ONE", "api_secret": "SECRET-ONE", "expected_ip": "203.0.113.7"}


@pytest.fixture(autouse=True)
def reset_live_credentials():
    live_runtime.set_live(None, None)
    yield
    live_runtime.set_live(None, None)


def _create(client, headers, **overrides):
    body = {"broker_id": "flattrade", "label": "My Flattrade", "values": dict(VALUES)}
    body.update(overrides)
    return client.post("/api/v1/broker-connections", json=body, headers=headers)


def _live_key() -> str:
    return live_runtime.live_selection()[1].get("api_key")


def _set_live(client, headers, connection_id, live=True):
    path = f"/api/v1/broker-connections/{connection_id}/live"
    return client.post(path, json={"live": live}, headers=headers)


def test_catalogue_lists_flattrade_without_an_order_capability(client, auth_headers):
    items = client.get("/api/v1/brokers", headers=auth_headers).json()["items"]
    flattrade = next(i for i in items if i["id"] == "flattrade")
    assert flattrade["orders"] is False
    assert "live_quotes" in flattrade["capabilities"]
    assert {f["name"] for f in flattrade["fields"] if f["secret"]} == {"api_key", "api_secret"}
    assert not any("order" in c.value for c in Capability)


def test_catalogue_requires_login(client):
    assert client.get("/api/v1/brokers").status_code == 401


def test_create_stores_secrets_encrypted_and_never_returns_them(client, auth_headers, db):
    response = _create(client, auth_headers)
    assert response.status_code == 201
    body = response.json()
    assert body["secrets_set"] == ["api_key", "api_secret"]
    assert body["config"] == {"expected_ip": "203.0.113.7"}
    assert "SECRET-ONE" not in response.text and "KEY-ONE" not in response.text
    row = db.scalar(select(BrokerConnection))
    assert "SECRET-ONE" not in row.secrets_encrypted and "KEY-ONE" not in row.secrets_encrypted
    assert service.credentials_of(row).get("api_secret") == "SECRET-ONE"
    listed = client.get("/api/v1/broker-connections", headers=auth_headers)
    assert "SECRET-ONE" not in listed.text and "KEY-ONE" not in listed.text


def test_create_rejects_missing_secret_unknown_field_and_bad_choice(client, auth_headers):
    missing = _create(client, auth_headers, values={"api_key": "K"})
    assert missing.status_code == 422 and "API secret is required" in missing.text
    unknown = _create(client, auth_headers, values={**VALUES, "password": "x"})
    assert unknown.status_code == 422 and "password" in unknown.text
    choice = _create(client, auth_headers, values={**VALUES, "body_encoding": "xml"})
    assert choice.status_code == 422
    url = _create(client, auth_headers, values={**VALUES, "redirect_url": "localhost/cb"})
    assert url.status_code == 422


def test_unknown_broker_is_404_and_duplicate_label_is_422(client, auth_headers):
    assert _create(client, auth_headers, broker_id="nope").status_code == 404
    assert _create(client, auth_headers).status_code == 201
    assert _create(client, auth_headers).status_code == 422


def test_update_keeps_a_secret_that_is_left_out(client, auth_headers, db):
    connection_id = _create(client, auth_headers).json()["id"]
    response = client.patch(
        f"/api/v1/broker-connections/{connection_id}",
        json={"label": "Renamed", "values": {"api_key": "KEY-TWO", "expected_ip": ""}},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["label"] == "Renamed"
    assert response.json()["config"] == {}
    creds = service.credentials_of(db.scalar(select(BrokerConnection)))
    assert creds.get("api_key") == "KEY-TWO"
    assert creds.get("api_secret") == "SECRET-ONE"


def test_another_user_cannot_see_change_or_delete_a_connection(client, auth_headers, db):
    connection_id = _create(client, auth_headers).json()["id"]
    other = User(email="other@local", password_hash="x")
    db.add(other)
    db.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    assert client.get("/api/v1/broker-connections", headers=other_headers).json()["items"] == []
    path = f"/api/v1/broker-connections/{connection_id}"
    assert client.get(path, headers=other_headers).status_code == 404
    assert client.patch(path, json={"label": "x"}, headers=other_headers).status_code == 404
    assert client.delete(path, headers=other_headers).status_code == 404
    assert _set_live(client, other_headers, connection_id).status_code == 404
    assert client.post(path + "/check", headers=other_headers).status_code == 404
    assert client.get(path + "/login-url", headers=other_headers).status_code == 404


def test_only_one_live_connection_per_user_and_it_feeds_the_runtime(client, auth_headers):
    first = _create(client, auth_headers).json()["id"]
    second = _create(
        client,
        auth_headers,
        label="Second",
        values={"api_key": "KEY-B", "api_secret": "SECRET-B", "body_encoding": "json"},
    ).json()["id"]
    assert _live_key() == get_settings().flattrade_api_key

    _set_live(client, auth_headers, first)
    assert _live_key() == "KEY-ONE"
    _set_live(client, auth_headers, second)
    items = client.get("/api/v1/broker-connections", headers=auth_headers).json()["items"]
    assert [i["is_live"] for i in items] == [False, True]
    broker_id, live = live_runtime.live_selection()
    assert broker_id == "flattrade"
    assert (live.get("api_key"), live.get("api_secret"), live.get("body_encoding")) == (
        "KEY-B",
        "SECRET-B",
        "json",
    )

    client.delete(f"/api/v1/broker-connections/{second}", headers=auth_headers)
    assert _live_key() == get_settings().flattrade_api_key


def test_changing_the_live_key_ends_the_broker_session(client, auth_headers):
    runtime = live_runtime.get_runtime()
    runtime.sessions.store(token="old-token", client="CLIENT")
    connection_id = _create(client, auth_headers).json()["id"]
    assert runtime.sessions.current() is not None
    _set_live(client, auth_headers, connection_id)
    assert runtime.sessions.current() is None


def test_login_url_uses_the_connection_key(client, auth_headers):
    connection_id = _create(client, auth_headers).json()["id"]
    body = client.get(
        f"/api/v1/broker-connections/{connection_id}/login-url", headers=auth_headers
    ).json()
    assert body["url"].endswith("?app_key=KEY-ONE")
    assert body["auth"] == "redirect"


def test_legacy_login_url_follows_the_live_connection(client, auth_headers):
    connection_id = _create(client, auth_headers).json()["id"]
    _set_live(client, auth_headers, connection_id)
    body = client.get("/api/v1/broker/flattrade/login-url", headers=auth_headers).json()
    assert body["url"].endswith("?app_key=KEY-ONE")


def test_check_without_a_session_makes_no_broker_call(client, auth_headers, monkeypatch):
    runtime = live_runtime.get_runtime()
    runtime.sessions.clear()

    def forbidden(*args, **kwargs):
        raise AssertionError("no broker call is allowed without a session")

    monkeypatch.setattr(runtime.client, "call", forbidden)
    connection_id = _create(client, auth_headers).json()["id"]
    path = f"/api/v1/broker-connections/{connection_id}"
    not_live = client.post(path + "/check", headers=auth_headers).json()
    assert not_live == {
        "ok": True,
        "message": "Values look complete. Set this connection live to log in.",
        "live": False,
    }
    client.post(path + "/live", json={"live": True}, headers=auth_headers)
    logged_out = client.post(path + "/check", headers=auth_headers).json()
    assert logged_out["ok"] is True and logged_out["live"] is False
    stored = client.get(path, headers=auth_headers).json()
    assert stored["last_check_ok"] is True and stored["last_check_at"]


def test_check_with_a_session_asks_the_broker_once(client, auth_headers, monkeypatch):
    runtime = live_runtime.get_runtime()
    calls = []
    monkeypatch.setattr(runtime.client, "call", lambda endpoint, values: calls.append(endpoint))
    connection_id = _create(client, auth_headers).json()["id"]
    path = f"/api/v1/broker-connections/{connection_id}"
    client.post(path + "/live", json={"live": True}, headers=auth_headers)
    runtime.sessions.store(token="t", client="c")
    try:
        result = client.post(path + "/check", headers=auth_headers).json()
    finally:
        runtime.sessions.clear()
    assert result["ok"] is True and result["live"] is True
    assert calls == ["UserDetails"]


def test_encryption_round_trip_and_wrong_key():
    one = Settings(_env_file=None, credentials_key=Fernet.generate_key().decode())
    two = Settings(_env_file=None, credentials_key=Fernet.generate_key().decode())
    token = crypto.encrypt(one, {"api_secret": "S"})
    assert "S" != token and crypto.decrypt(one, token) == {"api_secret": "S"}
    with pytest.raises(crypto.CredentialsUnreadable):
        crypto.decrypt(two, token)
    assert crypto.decrypt(one, "") == {}


def test_development_key_is_derived_from_the_jwt_secret():
    a = Settings(_env_file=None, credentials_key="", jwt_secret="alpha")
    b = Settings(_env_file=None, credentials_key="", jwt_secret="beta")
    token = crypto.encrypt(a, {"k": "v"})
    assert crypto.decrypt(a, token) == {"k": "v"}
    with pytest.raises(crypto.CredentialsUnreadable):
        crypto.decrypt(b, token)


def test_unreadable_secrets_are_reported_not_raised(client, auth_headers, db):
    _create(client, auth_headers)
    row = db.scalar(select(BrokerConnection))
    row.secrets_encrypted = Fernet(Fernet.generate_key()).encrypt(b"{}").decode()
    db.commit()
    item = client.get("/api/v1/broker-connections", headers=auth_headers).json()["items"][0]
    assert item["secrets_readable"] is False and item["secrets_set"] == []


def test_credentials_repr_hides_secrets():
    creds = BrokerCredentials(secrets={"api_secret": "TOPSECRET"}, config={"a": "b"})
    assert "TOPSECRET" not in repr(creds)


def test_registry_rejects_a_duplicate_and_an_unknown_broker():
    integration = registry.get("flattrade")
    with pytest.raises(ValueError):
        registry.register(integration)
    with pytest.raises(Exception, match="unknown broker"):
        registry.get("missing")
