"""Production guard (D5): the app and the seed refuse unsafe production settings."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.db.base as db_base
import app.main as app_main
import scripts.seed as seed
from app.core.config import Settings
from app.core.production_guard import (
    ProductionConfigError,
    assert_production_ready,
)
from app.core.security import hash_password
from app.db.models import User

STRONG_SECRET = "x" * 48


def _settings(**overrides) -> Settings:
    values = {
        "environment": "production",
        "jwt_secret": STRONG_SECRET,
        "credentials_key": "a-real-credentials-key",
        **overrides,
    }
    return Settings(**values)


def _user(db, email: str, password: str) -> None:
    db.add(User(email=email, password_hash=hash_password(password)))
    db.commit()


def test_development_is_never_checked(db):
    _user(db, "owner@local", "changeme")
    dev = _settings(environment="development", jwt_secret="change-me-in-production")
    assert_production_ready(dev, lambda: db)  # no raise


def test_production_refuses_the_development_default_secret(session_factory):
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        assert_production_ready(_settings(jwt_secret="change-me-in-production"), session_factory)


def test_production_refuses_an_empty_secret(session_factory):
    with pytest.raises(ProductionConfigError, match="JWT_SECRET"):
        assert_production_ready(_settings(jwt_secret="   "), session_factory)


def test_production_refuses_while_a_user_has_the_seed_password(session_factory, db):
    _user(db, "owner@local", "changeme")
    with pytest.raises(ProductionConfigError) as caught:
        assert_production_ready(_settings(), session_factory)
    message = str(caught.value)
    assert "owner@local" in message
    assert "scripts.create_owner --reset-password" in message
    assert "changeme" not in message


def test_production_starts_with_a_real_secret_and_no_seed_password(session_factory, db):
    _user(db, "owner@local", "a-long-private-passphrase")
    assert_production_ready(_settings(), session_factory)  # no raise


def test_production_starts_with_no_users_yet(session_factory):
    assert_production_ready(_settings(), session_factory)  # first run before create_owner


def test_the_app_lifespan_refuses_to_start_in_production(monkeypatch, session_factory):
    monkeypatch.setattr(app_main, "settings", _settings(jwt_secret="change-me-in-production"))
    monkeypatch.setattr(db_base, "SessionLocal", session_factory, raising=False)
    with pytest.raises(Exception, match="refusing to start in production"):
        with TestClient(app_main.app):
            pass


def test_the_seed_refuses_to_run_in_production(monkeypatch):
    monkeypatch.setattr(seed, "get_settings", lambda: _settings())
    with pytest.raises(SystemExit, match="create_owner"):
        seed.main()


def test_production_refuses_an_empty_credentials_key(db):
    with pytest.raises(ProductionConfigError, match="CREDENTIALS_KEY is empty"):
        assert_production_ready(_settings(credentials_key=""), lambda: db)
