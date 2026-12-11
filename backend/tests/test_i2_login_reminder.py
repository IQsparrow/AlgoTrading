"""I-2 login reminder: sends are stored per IST day and slot, a slot is sent only in its window,
nothing on a non-trading day or when connected, the "connected" message once and only after a
reminder, and the text never carries a secret or a query string. No real Telegram: a fake
alerts sink collects the events.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.alerts.service import AlertEvent
from app.core.config import Settings
from app.core.time import IST, as_utc
from app.db.models import LoginReminderSend
from app.live.login_reminder import (
    CONNECTED,
    SLOTS,
    build_event,
    connections_link,
    decide,
    reminder_slots,
    run_login_reminder,
    slot_due,
    tick,
)

BACKEND = Path(__file__).resolve().parent.parent
MIGRATION = BACKEND / "migrations" / "versions" / "0025_login_reminder_sends.py"
MONDAY = date(2026, 12, 7)


class FakeAlerts:
    def __init__(self) -> None:
        self.events: list[AlertEvent] = []

    def submit(self, event: AlertEvent) -> bool:
        self.events.append(event)
        return True


def at(hour: int, minute: int, day: date = MONDAY) -> datetime:
    return as_utc(IST.localize(datetime(day.year, day.month, day.day, hour, minute)))


def always(_: date) -> bool:
    return True


def settings(**kw: object) -> Settings:
    base: dict[str, object] = {"login_reminder_enabled": True, "public_app_url": ""}
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


def kinds(alerts: FakeAlerts) -> list[str]:
    return [e.kind for e in alerts.events]


def test_slots_are_fixed_and_due_only_in_their_ten_minute_window():
    assert SLOTS == ("08:45", "09:10", "09:30")
    assert slot_due(IST.localize(datetime(2026, 12, 7, 8, 44)), "08:45") is False
    assert slot_due(IST.localize(datetime(2026, 12, 7, 8, 45)), "08:45") is True
    assert slot_due(IST.localize(datetime(2026, 12, 7, 8, 54, 59)), "08:45") is True
    assert slot_due(IST.localize(datetime(2026, 12, 7, 8, 55)), "08:45") is False


def test_configured_slot_replaces_the_first_one():
    assert reminder_slots(settings(login_reminder_at_ist="08:45")) == SLOTS
    assert reminder_slots(settings(login_reminder_at_ist="08:30")) == ("08:30", "09:10", "09:30")
    assert reminder_slots(settings(login_reminder_at_ist="bad")) == SLOTS


# -- pure decision --------------------------------------------------------------------------


def test_decide_sends_the_due_slot_once():
    day, todo = decide(at(8, 46), trading_day=always, connected=False, already_sent=set())
    assert (day, todo) == (MONDAY, ("08:45",))
    _, todo = decide(at(8, 47), trading_day=always, connected=False, already_sent={"08:45"})
    assert todo == ()


def test_decide_late_start_sends_nothing_for_missed_slots():
    _, todo = decide(at(14, 0), trading_day=always, connected=False, already_sent=set())
    assert todo == ()


def test_decide_nothing_on_a_non_trading_day():
    saturday = date(2026, 12, 12)
    from app.core.sessions import is_trading_day

    _, todo = decide(
        at(8, 46, saturday), trading_day=is_trading_day, connected=False, already_sent=set()
    )
    assert todo == ()
    _, todo = decide(
        at(8, 46), trading_day=lambda d: d != MONDAY, connected=False, already_sent=set()
    )
    assert todo == ()


def test_decide_connected_sends_no_reminder_and_connected_only_after_a_reminder():
    _, todo = decide(at(8, 46), trading_day=always, connected=True, already_sent=set())
    assert todo == ()
    _, todo = decide(at(8, 50), trading_day=always, connected=True, already_sent={"08:45"})
    assert todo == (CONNECTED,)
    _, todo = decide(
        at(8, 51), trading_day=always, connected=True, already_sent={"08:45", CONNECTED}
    )
    assert todo == ()


# -- with the store ------------------------------------------------------------------------


def test_tick_sends_once_per_slot_and_stores_it(session_factory):
    alerts = FakeAlerts()
    cfg = settings()
    for minute in (45, 46, 50, 54):
        tick(
            session_factory,
            cfg,
            now=at(8, minute),
            connected=False,
            alerts=alerts,
            trading_day=always,
        )
    assert kinds(alerts) == ["FLATTRADE_LOGIN_NEEDED"]
    for minute in (10, 15):
        tick(
            session_factory,
            cfg,
            now=at(9, minute),
            connected=False,
            alerts=alerts,
            trading_day=always,
        )
    assert len(alerts.events) == 2
    with session_factory() as s:
        rows = s.scalars(select(LoginReminderSend).order_by(LoginReminderSend.slot)).all()
    assert [(r.day, r.slot) for r in rows] == [(MONDAY, "08:45"), (MONDAY, "09:10")]
    assert rows[0].sent_at_utc.replace(tzinfo=None) == at(8, 45).replace(tzinfo=None)


def test_restart_does_not_resend_a_stored_slot(engine):
    """A fresh process: new session factory and new alerts sink over the same database."""
    first = FakeAlerts()
    tick(
        sessionmaker(bind=engine),
        settings(),
        now=at(8, 45),
        connected=False,
        alerts=first,
        trading_day=always,
    )
    assert len(first.events) == 1
    restarted = FakeAlerts()
    tick(
        sessionmaker(bind=engine),
        settings(),
        now=at(8, 48),
        connected=False,
        alerts=restarted,
        trading_day=always,
    )
    assert restarted.events == []


def test_late_start_sends_nothing_and_stores_nothing(session_factory):
    alerts = FakeAlerts()
    tick(
        session_factory,
        settings(),
        now=at(14, 0),
        connected=False,
        alerts=alerts,
        trading_day=always,
    )
    assert alerts.events == []
    with session_factory() as s:
        assert s.scalars(select(LoginReminderSend)).all() == []


def test_non_trading_day_sends_nothing(session_factory):
    alerts = FakeAlerts()
    saturday = date(2026, 12, 12)
    tick(session_factory, settings(), now=at(8, 45, saturday), connected=False, alerts=alerts)
    tick(
        session_factory,
        settings(),
        now=at(8, 45),
        connected=False,
        alerts=alerts,
        trading_day=lambda d: False,
    )  # an exchange holiday
    assert alerts.events == []


def test_connected_sends_no_reminder(session_factory):
    alerts = FakeAlerts()
    tick(
        session_factory,
        settings(),
        now=at(8, 45),
        connected=True,
        alerts=alerts,
        trading_day=always,
    )
    assert alerts.events == []
    with session_factory() as s:
        assert s.scalars(select(LoginReminderSend)).all() == []


def test_connected_message_once_and_only_after_a_reminder(session_factory, engine):
    alerts = FakeAlerts()
    tick(
        session_factory,
        settings(),
        now=at(8, 45),
        connected=False,
        alerts=alerts,
        trading_day=always,
    )
    for minute in (50, 51):
        tick(
            session_factory,
            settings(),
            now=at(8, minute),
            connected=True,
            alerts=alerts,
            trading_day=always,
        )
    # a restart later the same day does not send it again
    tick(
        sessionmaker(bind=engine),
        settings(),
        now=at(9, 12),
        connected=True,
        alerts=alerts,
        trading_day=always,
    )
    assert kinds(alerts) == ["FLATTRADE_LOGIN_NEEDED", "FLATTRADE_CONNECTED"]
    with session_factory() as s:
        slots = set(s.scalars(select(LoginReminderSend.slot)))
    assert slots == {"08:45", CONNECTED}


def test_a_second_process_cannot_store_the_same_slot(session_factory):
    with session_factory() as s:
        s.add(LoginReminderSend(day=MONDAY, slot="08:45", sent_at_utc=at(8, 45)))
        s.commit()
        s.add(LoginReminderSend(day=MONDAY, slot="08:45", sent_at_utc=at(8, 46)))
        with pytest.raises(IntegrityError):
            s.commit()


def test_loop_sends_through_the_store_and_stops(session_factory):
    alerts = FakeAlerts()
    stop = asyncio.Event()

    def connected() -> bool:
        stop.set()  # one pass is enough
        return False

    asyncio.run(
        run_login_reminder(
            stop,
            settings(),
            session_factory=session_factory,
            alerts=alerts,
            clock=lambda: at(9, 30),
            connected=connected,
            trading_day=always,
            poll_seconds=0.01,
        )
    )
    assert kinds(alerts) == ["FLATTRADE_LOGIN_NEEDED"]


def test_loop_does_nothing_when_disabled(session_factory):
    alerts = FakeAlerts()
    asyncio.run(
        run_login_reminder(
            asyncio.Event(),
            settings(login_reminder_enabled=False),
            session_factory=session_factory,
            alerts=alerts,
            clock=lambda: at(8, 45),
            trading_day=always,
        )
    )
    assert alerts.events == []


# -- message text --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://app.example.test/?token=abc123&api_key=k#frag",
        "https://user:secretpw@app.example.test:8443/base/?code=abc123",
        "https://app.example.test/",
    ],
)
def test_message_links_to_connections_without_secret_or_query(url):
    event = build_event("08:45", settings(public_app_url=url))
    text_all = f"{event.title} {event.body}"
    assert "/#/connections" in event.body
    for bad in ("?", "token", "abc123", "api_key", "secretpw", "user:", "code=", "frag"):
        assert bad not in text_all
    assert connections_link("https://user:secretpw@app.example.test:8443/base/?code=1") == (
        "https://app.example.test:8443/base/#/connections"
    )


def test_message_without_public_url_or_with_a_bad_one_has_no_link():
    for url in ("", "javascript:alert(1)", "not a url"):
        event = build_event("08:45", settings(public_app_url=url))
        assert "http" not in event.body and "?" not in event.body
    assert "?" not in build_event(CONNECTED, settings()).body


# -- migration 0025 -------------------------------------------------------------------------


def _load_migration():
    spec = importlib.util.spec_from_file_location("m0025", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_0025_upgrade_and_downgrade_on_sqlite():
    module = _load_migration()
    assert module.down_revision == "0024_fno_underlyings"
    eng = create_engine("sqlite://")
    with eng.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
        cols = {c["name"] for c in inspect(conn).get_columns("login_reminder_sends")}
        assert cols == {"id", "day", "slot", "sent_at_utc"}
        conn.execute(
            text(
                "INSERT INTO login_reminder_sends (id, day, slot, sent_at_utc) "
                "VALUES ('a', '2026-12-07', '08:45', '2026-12-07 03:15:00')"
            )
        )
        with pytest.raises(IntegrityError):
            with conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO login_reminder_sends (id, day, slot, sent_at_utc) "
                        "VALUES ('b', '2026-12-07', '08:45', '2026-12-07 03:16:00')"
                    )
                )
        with Operations.context(MigrationContext.configure(conn)):
            module.downgrade()
        assert "login_reminder_sends" not in inspect(conn).get_table_names()


PG_URL = os.environ.get("TEST_POSTGRES_URL", "")


@pytest.mark.skipif(not PG_URL, reason="set TEST_POSTGRES_URL to a disposable database")
def test_migration_0025_upgrade_downgrade_upgrade_on_postgres_with_no_drift():
    if "test" not in PG_URL.rsplit("/", 1)[-1]:
        pytest.fail("TEST_POSTGRES_URL must name a disposable database (name contains 'test')")
    import app.db.models  # noqa: F401
    from app.db.base import Base

    eng = create_engine(PG_URL, future=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))

    def alembic(*args: str) -> None:
        subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND,
            env={**os.environ, "DATABASE_URL": PG_URL},
            check=True,
            capture_output=True,
        )

    def tables() -> set[str]:
        with eng.connect() as conn:
            return set(inspect(conn).get_table_names())

    try:
        alembic("upgrade", "head")
        assert "login_reminder_sends" in tables()
        with eng.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
        alembic("downgrade", "0024_fno_underlyings")
        assert "login_reminder_sends" not in tables()
        alembic("upgrade", "head")
        assert "login_reminder_sends" in tables()
        with eng.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    finally:
        eng.dispose()
