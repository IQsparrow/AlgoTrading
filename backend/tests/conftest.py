"""Shared fixtures: in-memory SQLite DB, dependency override, auth token, temp CSV folder."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.alerts.service import AlertService, set_alerts
from app.core.config import get_settings
from app.core.security import create_access_token
from app.db import models  # noqa: F401  (registers all tables on Base.metadata)
from app.db.base import Base, get_db
from app.db.models import Instrument, User
from app.fno.underlyings import ensure_sample_underlyings
from app.main import app


@pytest.fixture(autouse=True)
def _no_feed_at_startup(monkeypatch):
    """A test that runs the app's start-up must never open the owner's real OrderFlow feed."""

    async def stay_off() -> None:
        return None

    monkeypatch.setattr("app.main._resume_orderflow", stay_off)
    monkeypatch.setattr("app.main._resume_india_orderflow", stay_off)


@pytest.fixture
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    with Session(eng) as seed:  # what migration 0024 seeds: the offline sample underlyings
        ensure_sample_underlyings(seed)
        seed.commit()
    yield eng
    Base.metadata.drop_all(eng)
    eng.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, future=True)


@pytest.fixture
def db(session_factory) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(session_factory) -> Iterator[TestClient]:
    def _override() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def live_spots(db: Session) -> None:
    """The spot instruments the contract files would give NIFTY and BANKNIFTY (D119): the live
    index takes its broker token from there."""
    from app.db.models import FnoUnderlying

    for key, symbol, name, token in (
        ("NIFTY", "NIFTY 50", "Nifty 50", "26000"),
        ("BANKNIFTY", "BANKNIFTY", "Nifty Bank", "26009"),
    ):
        spot = Instrument(
            symbol=symbol,
            exchange="NSE",
            segment="IDX",
            name=name,
            instrument_token=token,
            underlying_symbol=key,
        )
        db.add(spot)
        db.flush()
        entry = db.query(FnoUnderlying).filter(FnoUnderlying.key == key).one()
        entry.spot_instrument_id = spot.id
    db.commit()


@pytest.fixture
def user(db: Session) -> User:
    u = User(email="tester@local", password_hash="not-used-in-these-tests", role="owner")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def auth_headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


@pytest.fixture
def instrument(db: Session) -> Instrument:
    inst = Instrument(symbol="TESTSYM", exchange="NSE", segment="EQ", name="Test Symbol")
    db.add(inst)
    db.commit()
    db.refresh(inst)
    return inst


@pytest.fixture
def csv_dir(tmp_path, monkeypatch):
    """Point the CSV source at a temp folder for the whole test."""
    monkeypatch.setattr(get_settings(), "csv_data_dir", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def no_contract_file_download(monkeypatch) -> Iterator[None]:
    """No test may download the broker's contract files or start the daily refresh."""
    from app.fno import master_files

    monkeypatch.setattr(get_settings(), "fno_master_refresh_enabled", False)

    def refuse(url: str, settings: object = None) -> bytes:
        raise AssertionError("a test tried to download a contract file")

    monkeypatch.setattr(master_files, "download", refuse)
    yield


@pytest.fixture(autouse=True)
def no_real_alerts() -> Iterator[None]:
    """No test may send a real alert, whatever the developer's .env holds."""
    set_alerts(AlertService([]))
    yield
    set_alerts(None)


@pytest.fixture(autouse=True)
def no_real_telegram(monkeypatch) -> Iterator[None]:
    """No test may contact Telegram or leave a poller behind (D107)."""
    from app.telegram import poller, registry

    def refuse(url: str, payload: dict, timeout: float) -> tuple[int, dict]:
        raise AssertionError("a test tried to contact Telegram")

    monkeypatch.setattr(registry.get("bot_api"), "post", refuse)

    def refuse_account(*args: object, **kwargs: object) -> object:
        raise AssertionError("a test tried to log in to or read a Telegram account")

    account_client = registry.get("user_account").client  # type: ignore[attr-defined]
    monkeypatch.setattr(account_client, "make_raw", refuse_account)
    monkeypatch.setattr(poller, "_poller", None)
    yield
