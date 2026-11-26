"""Live Postgres checks (D80, D82): the single-runner lock and the live writer on migrated schema.

Needs a disposable Postgres database. Set TEST_POSTGRES_URL to a database whose name contains
"test"; its public schema is rebuilt with `alembic upgrade head`, so these tests see the schema
the migrations create. Skipped when the variable is not set.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

import app.db.models  # noqa: F401  (registers every table on Base)
from app.core.config import get_settings
from app.core.time import IST
from app.db.models import Candle, LiveQuoteSnapshot
from app.live.bars import ClosedMinute
from app.live.quotes import QuoteBook, rules_from_settings
from app.live.runner import LiveRunner
from app.live.session import SessionStore
from app.live.store import write_live_minutes
from tests.test_live_steps import _contract, _deploy, _dsl, _lot_history, _user

URL = os.environ.get("TEST_POSTGRES_URL", "")
NOW = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)
BACKEND = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_POSTGRES_URL to a disposable database")


@pytest.fixture
def pg():
    if "test" not in URL.rsplit("/", 1)[-1]:
        pytest.fail("TEST_POSTGRES_URL must name a disposable database (name contains 'test')")
    engine = create_engine(URL, pool_pre_ping=True, future=True)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    env = {**os.environ, "DATABASE_URL": URL}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True
    )
    try:
        yield sessionmaker(bind=engine, future=True)
    finally:
        engine.dispose()


def _runner(factory, label: str, calls: list[tuple[str, str]]) -> LiveRunner:
    runner = LiveRunner(
        session_factory=factory,
        sessions=SessionStore(clock=lambda: NOW),
        quotes=QuoteBook(),
        rules=rules_from_settings(get_settings()),
        settings=get_settings(),
    )

    def record(db, dep, now, halt, kill):  # the step itself is covered elsewhere
        calls.append((label, dep.id))
        return {"stepped_by": label}

    runner._step = record  # type: ignore[method-assign]
    return runner


def test_two_runners_on_one_postgres_only_one_steps_the_deployments(pg):
    setup = pg()
    try:
        user = _user(setup)
        _lot_history(setup)
        fut = _contract(setup, "NIFTY-FUT-LOCK", "35081")
        dep_id = _deploy(setup, user, fut, _dsl()).id
    finally:
        setup.close()

    calls: list[tuple[str, str]] = []
    first = _runner(pg, "first", calls)
    second = _runner(pg, "second", calls)
    results: dict[str, dict] = {}
    barrier = threading.Barrier(2)

    def loop(name: str, runner: LiveRunner) -> None:
        barrier.wait()  # both loops start together
        results[name] = runner.run_once(NOW)

    threads = [
        threading.Thread(target=loop, args=("first", first)),
        threading.Thread(target=loop, args=("second", second)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    winners = [name for name, result in results.items() if "skipped" not in result]
    losers = [name for name, result in results.items() if "skipped" in result]
    assert len(winners) == 1 and len(losers) == 1
    assert calls == [(winners[0], dep_id)]  # one deployment, stepped once, by the lock holder
    assert results[losers[0]]["skipped"] == "another process holds the live runner lock"

    holder, other = (first, second) if winners[0] == "first" else (second, first)
    assert other.owns_lock is False

    holder.release_lock()  # the holder stops; the other runner takes over on its next loop
    handover = other.run_once(NOW)
    assert "skipped" not in handover
    assert calls[-1] == (losers[0], dep_id)
    other.release_lock()


def _minute(hour: int, minute: int, price: str, bid: str) -> ClosedMinute:
    ts = IST.localize(datetime(2026, 11, 26, hour, minute)).astimezone(UTC)
    value = Decimal(price)
    return ClosedMinute(
        ts_utc=ts,
        open=value,
        high=value,
        low=value,
        close=value,
        volume=Decimal("10"),
        carried=False,
        bid=Decimal(bid),
        ask=value + Decimal("0.1"),
        quote_at=ts + timedelta(seconds=40),
    )


def test_live_minutes_and_their_snapshots_write_on_the_migrated_schema(pg):
    """A duplicate minute in one batch is written once. The snapshot row needs created_at, which
    the migration makes NOT NULL; this failed on the walk before the model fix."""
    db = pg()
    try:
        fut = _contract(db, "NIFTY-FUT-WRITE", "35082")
        written = write_live_minutes(
            db,
            fut,
            [
                _minute(10, 0, "100", "99.9"),
                _minute(10, 0, "100.5", "100.4"),  # the same minute again: the later one wins
                _minute(10, 1, "101", "100.9"),
            ],
        )
        assert written == 2
        assert db.scalar(select(func.count()).select_from(Candle)) == 2
        assert sorted(db.scalars(select(LiveQuoteSnapshot.bid)).all()) == [
            Decimal("100.4"),
            Decimal("100.9"),
        ]
    finally:
        db.close()
