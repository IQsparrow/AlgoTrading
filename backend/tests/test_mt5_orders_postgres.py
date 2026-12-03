"""Two paths racing for one order on Postgres (W-5F item 1): a sweep that expires it and a check-in
that delivers it, and a late `unknown` against a recorded result. SQLite cannot show this: there the
second writer simply waits for the first; on Postgres each writer re-checks its WHERE after the
other commits, and the conditional UPDATE is what keeps one of them from winning twice.

Skipped unless TEST_POSTGRES_URL is set, as the other Postgres tests are. The tables are made in a
private schema of that database, and the schema is dropped afterwards, so nothing else is touched.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import app.db.models  # noqa: F401  (registers every table on Base)
from app.core.config import get_settings
from app.db.base import Base
from app.db.models import Mt5Connection, Mt5Order, User
from app.mt5 import orders as order_flow

URL = os.environ.get("TEST_POSTGRES_URL", "")
SCHEMA = "w5f_races"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_POSTGRES_URL to a disposable database")


@pytest.fixture
def pg(monkeypatch):
    options = f"-csearch_path={SCHEMA}"
    engine = create_engine(URL, connect_args={"options": options}, pool_pre_ping=True)
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        conn.execute(text(f"CREATE SCHEMA {SCHEMA}"))
    Base.metadata.create_all(engine)
    monkeypatch.setattr(get_settings(), "mt5_orders_enabled", True)
    try:
        yield sessionmaker(bind=engine, future=True, expire_on_commit=False)
    finally:
        engine.dispose()
        cleanup = create_engine(URL)
        with cleanup.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
        cleanup.dispose()


def _seed(factory, *, status: str, source: str = "manual") -> tuple[str, str]:
    with factory() as db:
        user = User(email=f"{uuid.uuid4().hex}@x.test", password_hash="x", role="owner")
        db.add(user)
        db.flush()
        row = Mt5Connection(
            user_id=user.id,
            label="race",
            token_hash=uuid.uuid4().hex,
            account_json={"trade_mode": "demo", "balance": "10000"},
            last_seen_at=NOW,
        )
        db.add(row)
        db.flush()
        order = Mt5Order(
            connection_id=row.id,
            source=source,
            action="market",
            symbol="EURUSD.m",
            side="buy",
            volume=Decimal("0.01"),
            tag="AB:race",
            status=status,
            checks_json=[],
            expires_at=NOW + timedelta(seconds=30),
            created_at=NOW - timedelta(seconds=1),
            sent_at=NOW if status == "sent" else None,
        )
        db.add(order)
        db.commit()
        return row.id, order.id


def _status(factory, order_id: str) -> str:
    with factory() as db:
        return str(db.get(Mt5Order, order_id).status)


def _race(first, second) -> None:
    """Run `first`, which must leave its change uncommitted and return its session, and let
    `second` start while it is open; then commit `first`. `second` blocks on the row until then."""
    opened, release = threading.Event(), threading.Event()
    failures: list[BaseException] = []

    def hold() -> None:
        db = None
        try:
            db = first()
            opened.set()
            release.wait(5)
            db.commit()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the test thread
            failures.append(exc)
            opened.set()
        finally:
            if db is not None:
                db.close()

    def run() -> None:
        try:
            opened.wait(5)
            second()
        except BaseException as exc:  # noqa: BLE001
            failures.append(exc)

    holder, racer = threading.Thread(target=hold), threading.Thread(target=run)
    holder.start()
    racer.start()
    time.sleep(0.6)  # the racer is now waiting on the row the holder has changed
    release.set()
    holder.join(10)
    racer.join(10)
    if failures:
        raise failures[0]


def test_a_sweep_and_a_check_in_racing_for_a_queued_order_never_both_win(pg):
    row_id, order_id = _seed(pg, status="queued")
    handed: list[dict] = []

    def sweep_first():
        db = pg()
        order = db.get(Mt5Order, order_id)
        assert order_flow._finish(
            db, order, "expired", "too old", NOW, expected=("queued",)
        )  # the UPDATE ran; the commit is held back
        return db

    def check_in_second():
        with pg() as db:
            row = db.get(Mt5Connection, row_id)
            handed.extend(order_flow.hand_out(db, row, NOW))

    _race(sweep_first, check_in_second)
    assert handed == []  # the check-in saw the order expired once the sweep committed
    assert _status(pg, order_id) == "expired"


def test_a_check_in_that_delivers_first_wins_and_the_late_sweep_changes_nothing(pg):
    _, order_id = _seed(pg, status="queued")
    outcome: list[bool] = []

    def check_in_first():
        db = pg()
        moved = db.execute(
            text(
                "UPDATE mt5_orders SET status='sent', sent_at=:now WHERE id=:id AND status='queued'"
            ),
            {"now": NOW, "id": order_id},
        )
        assert moved.rowcount == 1
        return db

    def sweep_second():
        with pg() as db:
            order = db.get(Mt5Order, order_id)
            # what a sweep that read the order as queued does, after the check-in has claimed it
            outcome.append(
                order_flow._finish(db, order, "expired", "too old", NOW, expected=("queued",))
            )
            db.commit()

    _race(check_in_first, sweep_second)
    assert outcome == [False]
    assert _status(pg, order_id) == "sent"


def test_a_late_unknown_never_overwrites_a_result_that_arrived_at_the_same_time(pg):
    _, order_id = _seed(pg, status="sent")
    outcome: list[bool] = []

    def result_first():
        db = pg()
        order = db.get(Mt5Order, order_id)
        assert order_flow._finish(
            db, order, "done", "filled", NOW, expected=("sent", "unknown"), retcode=10009
        )
        return db

    def sweep_second():
        with pg() as db:
            order = db.get(Mt5Order, order_id)
            outcome.append(order_flow._mark_unknown(db, order, "no result within 10 seconds"))
            db.commit()

    _race(result_first, sweep_second)
    assert outcome == [False]
    assert _status(pg, order_id) == "done"
