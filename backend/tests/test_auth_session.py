"""Staying signed in (D127): a short access token in the page, renewed from an httpOnly cookie."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_session_token, hash_password
from app.core.time import now_utc
from app.db.models import User

AUTH = "/api/v1/auth"
PASSWORD = "a long enough password"


@pytest.fixture
def owner(db: Session) -> User:
    u = User(email="keeper@local", password_hash=hash_password(PASSWORD), role="owner")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _login(client: TestClient):
    return client.post(f"{AUTH}/login", json={"email": "keeper@local", "password": PASSWORD})


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_sets_an_httponly_strict_cookie_for_the_auth_routes_only(client, owner):
    r = _login(client)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("algo_session=")
    for part in ("HttpOnly", "SameSite=strict", "Path=/api/v1/auth", "Max-Age=604800"):
        assert part.lower() in cookie.lower(), part
    assert "secure" not in cookie.lower()  # plain http on this machine
    assert "algo_session" not in r.text  # never in the body
    https = client.post(
        f"{AUTH}/login",
        json={"email": "keeper@local", "password": PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert "secure" in https.headers["set-cookie"].lower()


def test_refresh_gives_a_working_access_token_and_renews_the_cookie(client, owner):
    _login(client)
    r = client.post(f"{AUTH}/refresh")
    assert r.status_code == 200, r.text
    assert r.headers["set-cookie"].startswith("algo_session=")
    me = client.get(f"{AUTH}/me", headers=_bearer(r.json()["access_token"]))
    assert me.json()["email"] == "keeper@local"


def test_refresh_without_a_cookie_or_with_a_bad_one_is_refused(client, owner):
    assert client.post(f"{AUTH}/refresh").status_code == 401
    client.cookies.set("algo_session", "not-a-token", path="/api/v1/auth")
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_an_expired_session_is_refused(client, owner):
    settings = get_settings()
    old = jwt.encode(
        {"sub": owner.id, "exp": now_utc() - timedelta(seconds=1), "typ": "session", "pwh": "x"},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    client.cookies.set("algo_session", old, path="/api/v1/auth")
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_the_session_token_is_never_a_bearer_token(client, owner):
    session = create_session_token(owner.id, owner.password_hash)
    assert client.get(f"{AUTH}/me", headers=_bearer(session)).status_code == 401


def test_an_access_token_is_not_a_session(client, owner):
    access = _login(client).json()["access_token"]
    client.cookies.clear()
    client.cookies.set("algo_session", access, path="/api/v1/auth")
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_a_password_change_ends_other_sessions_and_keeps_this_one(client, owner, db):
    stolen = create_session_token(owner.id, owner.password_hash)
    access = _login(client).json()["access_token"]
    r = client.post(
        f"{AUTH}/password",
        json={"current_password": PASSWORD, "new_password": "another long password"},
        headers=_bearer(access),
    )
    assert r.status_code == 204
    assert client.post(f"{AUTH}/refresh").status_code == 200  # this browser's cookie was renewed
    client.cookies.clear()
    client.cookies.set("algo_session", stolen, path="/api/v1/auth")
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_an_inactive_user_cannot_renew(client, owner, db):
    _login(client)
    owner.is_active = False
    db.commit()
    assert client.post(f"{AUTH}/refresh").status_code == 401


def test_logout_removes_the_cookie(client, owner):
    _login(client)
    r = client.post(f"{AUTH}/logout")
    assert r.status_code == 204
    assert (
        "algo_session=" in r.headers["set-cookie"]
        and "max-age=0" in r.headers["set-cookie"].lower()
    )
    assert client.post(f"{AUTH}/refresh").status_code == 401
