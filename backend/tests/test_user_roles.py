"""Owner and member roles (D95): members keep to their own data; server-wide actions and user
management belong to an owner."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.brokers import service as broker_connections
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import BrokerConnection, User
from app.live import runtime as live_runtime

PASSWORD = "a-long-enough-password"


@pytest.fixture
def member(db) -> User:
    user = User(email="member@local", password_hash=hash_password(PASSWORD))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def member_headers(member) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(member.id)}"}


@pytest.fixture(autouse=True)
def reset_live():
    live_runtime.set_live(None, None)
    yield
    live_runtime.set_live(None, None)


def test_a_new_user_is_a_member_by_default(member):
    assert member.role == "member" and member.is_active is True


def test_me_reports_the_role(client, auth_headers, member_headers):
    assert client.get("/api/v1/auth/me", headers=auth_headers).json()["role"] == "owner"
    assert client.get("/api/v1/auth/me", headers=member_headers).json()["role"] == "member"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/api/v1/data/ingest", {}),
        ("put", "/api/v1/system/kill-switch", {"enabled": True}),
        ("post", "/api/v1/alerts/test", None),
        ("get", "/api/v1/broker/live/login-url", None),
        ("get", "/api/v1/broker/live/diagnostics?instrument_token=1", None),
        ("post", "/api/v1/broker/live/logout", None),
        ("get", "/api/v1/users", None),
        ("post", "/api/v1/users", {"email": "x@local", "password": PASSWORD}),
    ],
)
def test_server_wide_actions_are_refused_for_a_member(client, member_headers, method, path, body):
    response = client.request(method, path, json=body, headers=member_headers)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_a_member_can_still_read_shared_state(client, member_headers):
    assert client.get("/api/v1/system/kill-switch", headers=member_headers).status_code == 200
    assert client.get("/api/v1/broker/live/status", headers=member_headers).status_code == 200
    assert client.get("/api/v1/instruments", headers=member_headers).status_code == 200
    assert client.get("/api/v1/brokers", headers=member_headers).status_code == 200


def test_a_member_can_save_a_broker_but_cannot_make_it_the_live_feed(client, member_headers, db):
    created = client.post(
        "/api/v1/broker-connections",
        json={
            "broker_id": "flattrade",
            "label": "Mine",
            "values": {"api_key": "MEMBER-KEY", "api_secret": "MEMBER-SECRET"},
        },
        headers=member_headers,
    )
    assert created.status_code == 201
    path = f"/api/v1/broker-connections/{created.json()['id']}/live"
    refused = client.post(path, json={"live": True}, headers=member_headers)
    assert refused.status_code == 403
    assert live_runtime.live_selection()[1].get("api_key") != "MEMBER-KEY"


def test_a_stale_live_flag_on_a_members_connection_never_feeds_the_runtime(db, member):
    """Even if the flag is set in the database, only an active owner's connection is used."""
    connection = broker_connections.create_connection(
        db,
        member,
        broker_id="flattrade",
        label="Mine",
        values={"api_key": "MEMBER-KEY", "api_secret": "S"},
    )
    row = db.get(BrokerConnection, connection.id)
    row.is_live = True
    db.commit()
    broker_connections.refresh_live(db)
    assert live_runtime.live_selection()[1].get("api_key") != "MEMBER-KEY"


def test_an_owner_demoted_to_member_loses_the_live_feed(client, auth_headers, db, user):
    second = User(email="owner2@local", password_hash=hash_password(PASSWORD), role="owner")
    db.add(second)
    db.commit()
    created = client.post(
        "/api/v1/broker-connections",
        json={
            "broker_id": "flattrade",
            "label": "Owner feed",
            "values": {"api_key": "OWNER-KEY", "api_secret": "S"},
        },
        headers=auth_headers,
    ).json()
    live_path = f"/api/v1/broker-connections/{created['id']}/live"
    client.post(live_path, json={"live": True}, headers=auth_headers)
    assert live_runtime.live_selection()[1].get("api_key") == "OWNER-KEY"
    second_headers = {"Authorization": f"Bearer {create_access_token(second.id)}"}
    demoted = client.patch(
        f"/api/v1/users/{user.id}", json={"role": "member"}, headers=second_headers
    )
    assert demoted.status_code == 200
    assert live_runtime.live_selection()[1].get("api_key") != "OWNER-KEY"


def test_owner_creates_lists_and_updates_users(client, auth_headers, db):
    created = client.post(
        "/api/v1/users", json={"email": "new@local", "password": PASSWORD}, headers=auth_headers
    )
    assert created.status_code == 201 and created.json()["role"] == "member"
    assert PASSWORD not in created.text and "password" not in created.json()
    listed = client.get("/api/v1/users", headers=auth_headers).json()["items"]
    assert [u["email"] for u in listed] == ["tester@local", "new@local"]

    def post(**body):
        return client.post("/api/v1/users", json=body, headers=auth_headers)

    assert post(email="new@local", password=PASSWORD).status_code == 422  # duplicate
    assert post(email="bad email", password=PASSWORD).status_code == 422
    assert post(email="short@local", password="short").status_code == 422
    assert post(email="r@local", password=PASSWORD, role="admin").status_code == 422

    user_id = created.json()["id"]
    changed = client.patch(
        f"/api/v1/users/{user_id}",
        json={"password": "another-long-password", "role": "owner"},
        headers=auth_headers,
    )
    assert changed.json()["role"] == "owner"
    row = db.scalar(select(User).where(User.email == "new@local"))
    assert verify_password("another-long-password", row.password_hash)
    assert client.patch("/api/v1/users/missing", json={}, headers=auth_headers).status_code == 404


def test_the_last_active_owner_cannot_be_demoted_or_switched_off(client, auth_headers, user):
    path = f"/api/v1/users/{user.id}"
    assert client.patch(path, json={"role": "member"}, headers=auth_headers).status_code == 422
    assert client.patch(path, json={"is_active": False}, headers=auth_headers).status_code == 422
    assert client.get("/api/v1/auth/me", headers=auth_headers).json()["role"] == "owner"


def test_a_switched_off_user_cannot_log_in_or_use_an_old_token(
    client, auth_headers, member, member_headers
):
    login = {"email": "member@local", "password": PASSWORD}
    assert client.post("/api/v1/auth/login", json=login).status_code == 200
    off = client.patch(
        f"/api/v1/users/{member.id}", json={"is_active": False}, headers=auth_headers
    )
    assert off.json()["is_active"] is False
    assert client.post("/api/v1/auth/login", json=login).status_code == 401
    assert client.get("/api/v1/auth/me", headers=member_headers).status_code == 401


def test_a_user_changes_their_own_password(client, member, member_headers, db):
    def change(current, new):
        return client.post(
            "/api/v1/auth/password",
            json={"current_password": current, "new_password": new},
            headers=member_headers,
        )

    assert change("wrong", "a-brand-new-password").status_code == 401
    assert change(PASSWORD, "short").status_code == 422
    assert change(PASSWORD, "a-brand-new-password").status_code == 204
    db.refresh(member)
    assert verify_password("a-brand-new-password", member.password_hash)
    assert client.post("/api/v1/auth/password", json={}).status_code == 401
