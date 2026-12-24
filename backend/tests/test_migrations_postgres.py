"""Migration 0008 (drift fix): upgrade, downgrade, and upgrade again on a disposable Postgres
database, with a clean autogenerate compare against the models at each head.

Set TEST_POSTGRES_URL to a database whose name contains "test"; its public schema is rebuilt.
Skipped when the variable is not set.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text

import app.db.models  # noqa: F401  (registers every table on Base)
from app.db.base import Base

URL = os.environ.get("TEST_POSTGRES_URL", "")
BACKEND = Path(__file__).resolve().parent.parent
HEAD = "0008_backtest_json_drift"
PREVIOUS = "0007_live_1bd"
BACKTEST_JSON_COLUMNS = (
    ("backtest_metrics", "metrics_json"),
    ("backtest_runs", "cost_model_json"),
    ("backtest_runs", "config_json"),
    ("backtest_runs", "data_snapshot_json"),
    ("backtest_runs", "report_json"),
    ("backtest_trades", "costs_json"),
)

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_POSTGRES_URL to a disposable database")


@pytest.fixture
def engine():
    if "test" not in URL.rsplit("/", 1)[-1]:
        pytest.fail("TEST_POSTGRES_URL must name a disposable database (name contains 'test')")
    eng = create_engine(URL, pool_pre_ping=True, future=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    yield eng
    eng.dispose()


def _alembic(*args: str) -> None:
    env = {**os.environ, "DATABASE_URL": URL}
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
    )


def _column_type(engine, table: str, column: str) -> str:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name = :table AND column_name = :column"
            ),
            {"table": table, "column": column},
        ).scalar_one()


def _drift(engine) -> list:
    with engine.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)


def test_migration_0008_upgrades_downgrades_and_upgrades_again_with_a_clean_compare(engine):
    _alembic("upgrade", "head")
    assert {_column_type(engine, t, c) for t, c in BACKTEST_JSON_COLUMNS} == {"json"}
    assert _drift(engine) == []

    _alembic("downgrade", PREVIOUS)
    assert {_column_type(engine, t, c) for t, c in BACKTEST_JSON_COLUMNS} == {"jsonb"}

    _alembic("upgrade", HEAD)
    assert {_column_type(engine, t, c) for t, c in BACKTEST_JSON_COLUMNS} == {"json"}

    # Later migrations add tables, so the clean compare is against the latest head, not 0008.
    _alembic("upgrade", "head")
    assert _drift(engine) == []
