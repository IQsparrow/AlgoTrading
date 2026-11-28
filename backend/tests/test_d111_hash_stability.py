"""D111 changed the simulator and the rule document. A run of a 1.0 to 1.4 document must still
give the `result_sha256` it gave on the commit before D111 (539ad50).

The hashes below were taken on that commit, before any D111 edit, with fixed ids and a pinned
clock: this same file was run there and its output pasted here. The option model run is also
pinned by `test_option_real_premiums.py` (D108).
"""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.data.sample import synthetic_bars, write_csv
from app.db.models import Instrument, Strategy, StrategyVersion, User
from app.fno.catalog import upsert_synthetic_contracts

API = "/api/v1"
FIXED_NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)

ALWAYS = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}],
}
NEVER = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}],
}
CROSS_UP = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "crossover", "left": "fast", "right": "slow", "direction": "above"}],
}
CROSS_DOWN = {
    "type": "group",
    "op": "AND",
    "conditions": [{"type": "crossover", "left": "fast", "right": "slow", "direction": "below"}],
}
EMAS = [
    {"id": "fast", "type": "EMA", "params": {"period": 5}},
    {"id": "slow", "type": "EMA", "params": {"period": 13}},
]


def _doc(version: str, **parts) -> dict:
    doc = {
        "dsl_schema_version": version,
        "meta": {"name": f"hash {version}"},
        "context": {"timeframe": "15m"},
        "indicators": [],
        "entry": ALWAYS,
        "exit": NEVER,
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "10"},
            "stop_loss": {"method": "percent", "value": "1.5"},
        },
    }
    doc.update(copy.deepcopy(parts))
    return doc


DOCS: dict[str, dict] = {
    "eq_10_stop_target": _doc(
        "1.0",
        risk={
            "position_sizing": {"method": "fixed_qty", "value": "10"},
            "stop_loss": {"method": "percent", "value": "1.5"},
            "target": {"method": "rr", "value": "2"},
        },
    ),
    "eq_13_shorts_trail_time": _doc(
        "1.3",
        context={"timeframe": "15m", "exit_time": "15:00"},
        indicators=EMAS,
        entry=CROSS_UP,
        exit=CROSS_DOWN,
        short_entry=CROSS_DOWN,
        short_exit=CROSS_UP,
        risk={
            "position_sizing": {"method": "percent_capital", "value": "20"},
            "stop_loss": {"method": "percent", "value": "1"},
            "trailing_stop": {"enabled": True, "method": "percent", "value": "0.5"},
            "max_daily_loss": "5000",
        },
    ),
    "fut_12_daily_continuous": _doc(
        "1.2",
        context={"timeframe": "1d"},
        risk={
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
        },
    ),
    "fut_11_intraday_shorts": _doc(
        "1.1",
        indicators=EMAS,
        entry=CROSS_UP,
        exit=CROSS_DOWN,
        short_entry=CROSS_DOWN,
        short_exit=CROSS_UP,
        risk={
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "0.4"},
            "target": {"method": "rr", "value": "2"},
        },
    ),
    "opt_12_atm_call": _doc(
        "1.2",
        option={"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
        risk={
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
        },
    ),
    "opt_13_put_target_trail": _doc(
        "1.3",
        context={"timeframe": "15m", "exit_time": "15:00"},
        option={"right": "PE", "moneyness": "ATM+1", "expiry": "CURRENT_WEEK"},
        risk={
            "position_sizing": {"method": "percent_capital", "value": "5"},
            "stop_loss": {"method": "percent", "value": "20"},
            "target": {"method": "percent", "value": "30"},
            "trailing_stop": {"enabled": True, "method": "percent", "value": "15"},
        },
    ),
}

EQUITY = ("2025-11-24T00:00:00+05:30", "2025-12-31T00:00:00+05:30")
WEEK = ("2026-10-26T00:00:00+05:30", "2026-10-29T23:59:59+05:30")
FORTNIGHT = ("2026-10-12T00:00:00+05:30", "2026-10-29T23:59:59+05:30")

# name -> (instrument id, range, capital, cost model, contract mode)
RUNS: dict[str, tuple[str, tuple[str, str], str, str, str]] = {
    "eq_10_stop_target": ("inst-eq", EQUITY, "100000", "in_equity_intraday_v1", "specific"),
    "eq_13_shorts_trail_time": ("inst-eq", EQUITY, "100000", "in_equity_intraday_v1", "specific"),
    "fut_12_daily_continuous": ("inst-nifty", FORTNIGHT, "5000000", "in_fno_v1", "continuous"),
    "fut_11_intraday_shorts": ("inst-nifty", WEEK, "5000000", "in_fno_v1", "continuous"),
    "opt_12_atm_call": ("inst-nifty", WEEK, "5000000", "in_fno_v1", "specific"),
    "opt_13_put_target_trail": ("inst-nifty", WEEK, "5000000", "in_fno_v1", "specific"),
}

# Taken on commit 539ad50, before D111.
BEFORE_D111: dict[str, str] = {
    "eq_10_stop_target": "0459d7ad900f9df4ef7a10769f4bfb1dde2fd1e341600f3b39144259aa6c81e9",
    "eq_13_shorts_trail_time": "1187227ec8d96c370d109411a6cb770db8662cca355ed69d399b6157679a66e8",
    "fut_11_intraday_shorts": "89cb0ca39063dd98d11f77bfae1ef83528aa11ba955a7a8619b9dd5f13052af2",
    "fut_12_daily_continuous": "f4a4c7f8747870009d134bec494a809e049bad53958f2f6afb63caa0ff537ec3",
    "opt_12_atm_call": "fe940b8e926636e8cb407bb6c25b30a40d34575163184f6d7c8dec35bcd94de0",
    "opt_13_put_target_trail": "eb627a5cf1c906e4fa930bf7616336af1e854a5bdc217b573f92fcab95399d1b",
}


@pytest.fixture
def world(client: TestClient, auth_headers, db: Session, user: User, csv_dir, monkeypatch):
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    db.add_all(
        [
            Instrument(id="inst-eq", symbol="TESTSYM", exchange="NSE", segment="EQ", name="Test"),
            Instrument(id="inst-nifty", symbol="NIFTY 50", exchange="NSE", segment="IDX"),
            Strategy(id="strat-hash", user_id=user.id, name="hash"),
        ]
    )
    for number, (name, doc) in enumerate(DOCS.items(), start=1):
        db.add(
            StrategyVersion(
                id=f"ver-{name}",
                strategy_id="strat-hash",
                version_int=number,
                dsl_json=doc,
                dsl_schema_version=doc["dsl_schema_version"],
            )
        )
    db.commit()
    upsert_synthetic_contracts(db, as_of=date(2026, 10, 12))
    db.commit()
    write_csv(csv_dir / "TESTSYM_15m.csv", synthetic_bars("TESTSYM", "15m", date(2025, 11, 24), 10))
    job = client.post(
        f"{API}/data/ingest",
        json={
            "source": "csv",
            "instrument_id": "inst-eq",
            "timeframe": "15m",
            "from": "2025-11-01T00:00:00+05:30",
            "to": "2026-01-31T00:00:00+05:30",
        },
        headers=auth_headers,
    ).json()
    assert job["status"] == "SUCCEEDED"


def run_one(client: TestClient, headers, name: str) -> dict:
    instrument_id, (from_ts, to_ts), capital, cost_model, mode = RUNS[name]
    response = client.post(
        f"{API}/backtests",
        json={
            "strategy_version_id": f"ver-{name}",
            "instrument_id": instrument_id,
            "from_ts": from_ts,
            "to_ts": to_ts,
            "initial_capital": capital,
            "slippage_bps": "5",
            "cost_model": cost_model,
            "contract_mode": mode,
        },
        headers=headers,
    )
    assert response.status_code == 200, f"{name}: {response.text}"
    return response.json()


@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_run_of_an_older_document_keeps_its_hash(
    client: TestClient, auth_headers, world, name: str
):
    run = run_one(client, auth_headers, name)
    trades = client.get(f"{API}/backtests/{run['id']}/trades", headers=auth_headers).json()
    assert trades, "a run without trades would not prove much"
    assert run["result_sha256"] == BEFORE_D111[name]
