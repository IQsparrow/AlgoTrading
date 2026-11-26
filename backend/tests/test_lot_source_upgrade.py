"""D60 upgrade. A database seeded before D60 holds lowercase "synthetic" lot rows dated 2026-11-26.
After migration 0006 the same NIFTY continuous backtest must succeed, with no seed re-run."""

from __future__ import annotations

import importlib.util
from datetime import UTC, date, datetime
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.db.models import Instrument, InstrumentLotSize
from app.fno.catalog import lot_on, upsert_synthetic_contracts
from app.fno.lots import LotSizeError

API = "/api/v1"
# 26 Nov 09:30 IST; 25 Nov is the last completed session.
FIXED_NOW = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
MIGRATION = (
    Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0006_lot_source_d60.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("lot_source_d60", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pre_d60_lot_table(db: Session) -> None:
    """Pre-D60 schema (no source CHECK) holding only the legacy NIFTY row."""
    db.execute(text("DROP TABLE instrument_lot_sizes"))
    db.execute(
        text(
            "CREATE TABLE instrument_lot_sizes ("
            " id VARCHAR PRIMARY KEY, created_at DATETIME NOT NULL,"
            " underlying_symbol VARCHAR(50) NOT NULL, instrument_id VARCHAR(64) NOT NULL,"
            " effective_from DATE NOT NULL, lot_size INTEGER NOT NULL, source VARCHAR(32) NOT NULL,"
            " CONSTRAINT uq_lot_size_as_of"
            " UNIQUE (underlying_symbol, instrument_id, effective_from))"
        )
    )
    db.execute(
        text(
            "INSERT INTO instrument_lot_sizes (id, created_at, underlying_symbol, instrument_id,"
            " effective_from, lot_size, source)"
            " VALUES ('legacy-nifty', '2026-11-25 18:39:58', 'NIFTY', '', '2026-11-26', 50,"
            " 'synthetic')"
        )
    )
    db.commit()


def _fut_dsl() -> dict:
    def always(const: str) -> dict:
        cond = {"type": "compare", "left": "close", "op": ">", "right": {"const": const}}
        return {"type": "group", "op": "AND", "conditions": [cond]}

    return {
        "dsl_schema_version": "1.2",
        "meta": {"name": "nifty fut"},
        "context": {"timeframe": "5m"},
        "indicators": [],
        "entry": always("0"),
        "exit": always("1000000"),
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
        },
    }


def test_pre_d60_database_runs_the_nifty_continuous_backtest_after_upgrade(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    db.add(Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50"))
    db.commit()
    upsert_synthetic_contracts(db, as_of=date(2026, 11, 16))
    db.commit()
    _pre_d60_lot_table(db)
    nifty = db.query(Instrument).filter_by(symbol="NIFTY 50").one()

    sid = client.post(f"{API}/strategies", json={"name": "nifty-fut"}, headers=auth_headers)
    version = client.post(
        f"{API}/strategies/{sid.json()['id']}/versions",
        json={"dsl_json": _fut_dsl()},
        headers=auth_headers,
    )
    assert version.status_code == 200, version.text
    body = {
        "strategy_version_id": version.json()["id"],
        "instrument_id": nifty.id,
        "from_ts": "2026-11-16T00:00:00+05:30",
        "to_ts": "2026-11-25T23:59:59+05:30",
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
        "contract_mode": "continuous",
    }

    # Legacy lowercase rows are invisible to the SYNTHETIC lookup. A request made before the
    # upgrade is not a valid probe: load_continuous re-runs upsert_synthetic_contracts and
    # self-heals the series, so the refusal path is only reachable via lot_on directly.
    with pytest.raises(LotSizeError):
        lot_on(db, "NIFTY", date(2026, 11, 16))

    assert _migration().rebuild_synthetic_lots(db.connection(), FIXED_NOW) == 1
    db.commit()
    assert lot_on(db, "NIFTY", date(2026, 11, 16)) == 50

    after = client.post(f"{API}/backtests", json=body, headers=auth_headers)
    assert after.status_code == 200, after.text
    assert after.json()["status"] == "SUCCEEDED"

    nifty_rows = db.scalars(
        select(InstrumentLotSize).where(InstrumentLotSize.underlying_symbol == "NIFTY")
    ).all()
    assert [(r.source, r.effective_from, r.lot_size) for r in nifty_rows] == [
        ("SYNTHETIC", date(2025, 12, 11), 50)
    ]


def test_rebuild_is_idempotent_and_keeps_the_series_start(db: Session):
    _pre_d60_lot_table(db)
    migration = _migration()
    assert migration.rebuild_synthetic_lots(db.connection(), FIXED_NOW) == 1
    db.commit()
    first = db.scalars(select(InstrumentLotSize)).all()
    assert [(r.source, r.effective_from) for r in first] == [("SYNTHETIC", date(2025, 12, 11))]

    assert migration.rebuild_synthetic_lots(db.connection(), FIXED_NOW) == 0
    db.commit()
    again = db.scalars(select(InstrumentLotSize)).all()
    assert [(r.source, r.effective_from) for r in again] == [("SYNTHETIC", date(2025, 12, 11))]


def test_lot_source_is_constrained_to_the_enum(db: Session):
    db.add(
        InstrumentLotSize(
            underlying_symbol="NIFTY",
            instrument_id="",
            effective_from=date(2026, 11, 26),
            lot_size=50,
            source="synthetic",
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
