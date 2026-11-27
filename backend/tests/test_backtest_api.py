"""Backtest API (docs/05, docs/07 Part A): end-to-end run on ingested data, reproducibility,
refusals, ownership."""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.data.sample import synthetic_bars, write_csv
from app.db.models import Candle, Instrument, User

API = "/api/v1"
STRATEGIES = f"{API}/strategies"
BACKTESTS = f"{API}/backtests"
FROM = "2025-11-24T00:00:00+05:30"
TO = "2025-12-31T00:00:00+05:30"


def _dsl(timeframe: str = "15m", **risk_overrides) -> dict:
    """Long on every bar, exit never, so trades are driven by stop, target, and the MIS
    square-off."""
    risk = {
        "position_sizing": {"method": "fixed_qty", "value": "10"},
        "stop_loss": {"method": "percent", "value": "1.5"},
        "target": {"method": "rr", "value": "2"},
        "trailing_stop": {"enabled": False},
    }
    risk.update(risk_overrides)
    return {
        "dsl_schema_version": "1.0",
        "meta": {"name": "Always long"},
        "context": {"timeframe": timeframe},
        "indicators": [],
        "entry": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
            ],
        },
        "exit": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
            ],
        },
        "risk": risk,
    }


def _version(client: TestClient, headers, dsl: dict) -> str:
    sid = client.post(STRATEGIES, json={"name": "bt"}, headers=headers).json()["id"]
    r = client.post(
        f"{STRATEGIES}/{sid}/versions", json={"dsl_json": copy.deepcopy(dsl)}, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _ingest(
    client: TestClient, headers, instrument: Instrument, csv_dir, timeframe: str = "15m"
) -> None:
    write_csv(
        csv_dir / f"TESTSYM_{timeframe}.csv",
        synthetic_bars("TESTSYM", timeframe, date(2025, 11, 24), 10),
    )
    job = client.post(
        f"{API}/data/ingest",
        json={
            "source": "csv",
            "instrument_id": instrument.id,
            "timeframe": timeframe,
            "from": "2025-11-01T00:00:00+05:30",
            "to": "2026-01-31T00:00:00+05:30",
        },
        headers=headers,
    ).json()
    assert job["status"] == "SUCCEEDED"


def _body(version_id: str, instrument: Instrument, **overrides) -> dict:
    body = {
        "strategy_version_id": version_id,
        "instrument_id": instrument.id,
        "from_ts": FROM,
        "to_ts": TO,
        "initial_capital": "100000",
        "slippage_bps": "5",
        "cost_model": "in_equity_intraday_v1",
    }
    body.update(overrides)
    return body


def _run(client: TestClient, headers, instrument: Instrument, csv_dir) -> dict:
    _ingest(client, headers, instrument, csv_dir)
    version_id = _version(client, headers, _dsl())
    r = client.post(BACKTESTS, json=_body(version_id, instrument), headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_run_succeeds_and_costs_are_itemized_per_trade(
    client: TestClient, auth_headers, instrument, csv_dir
):
    run = _run(client, auth_headers, instrument, csv_dir)
    assert run["status"] == "SUCCEEDED"
    assert len(run["result_sha256"]) == 64
    assert run["cost_model"]["model_id"] == "in_equity_intraday_v1"

    trades = client.get(f"{BACKTESTS}/{run['id']}/trades", headers=auth_headers).json()
    assert trades, "the always-long strategy should trade on the synthetic series"
    total_costs = sum(Decimal(t["costs"]) for t in trades)
    assert total_costs == Decimal(run["costs_itemized"]["total"])
    for t in trades:
        assert Decimal(t["costs"]) == Decimal(t["costs_json"]["buy"]["total"]) + Decimal(
            t["costs_json"]["sell"]["total"]
        )


def test_equity_reconciles_to_capital_plus_net_pnl(
    client: TestClient, auth_headers, instrument, csv_dir
):
    run = _run(client, auth_headers, instrument, csv_dir)
    trades = client.get(f"{BACKTESTS}/{run['id']}/trades", headers=auth_headers).json()
    report = client.get(f"{BACKTESTS}/{run['id']}/report", headers=auth_headers).json()
    net = sum(Decimal(t["pnl"]) for t in trades)
    assert Decimal(report["equity_curve"][-1]["equity"]) == Decimal("100000") + net
    assert Decimal(run["metrics"]["net_pnl"]) == net


def test_rerun_with_identical_inputs_reproduces_the_same_hash_and_trades(
    client, auth_headers, instrument, csv_dir
):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _dsl())
    first = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers).json()
    second = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers).json()
    assert first["id"] != second["id"]
    assert first["result_sha256"] == second["result_sha256"]
    assert first["metrics"] == second["metrics"]
    trades_a = client.get(f"{BACKTESTS}/{first['id']}/trades", headers=auth_headers).json()
    trades_b = client.get(f"{BACKTESTS}/{second['id']}/trades", headers=auth_headers).json()
    assert trades_a == trades_b


def test_metrics_and_report_endpoints_expose_the_stored_result(
    client, auth_headers, instrument, csv_dir
):
    run = _run(client, auth_headers, instrument, csv_dir)
    metrics = client.get(f"{BACKTESTS}/{run['id']}/metrics", headers=auth_headers).json()
    assert {"net_pnl", "total_costs", "number_of_trades", "max_drawdown", "sharpe_like"} <= set(
        metrics
    )
    report = client.get(f"{BACKTESTS}/{run['id']}/report", headers=auth_headers).json()
    assert report["result_sha256"] == run["result_sha256"]
    assert report["data_snapshot"]["quality_gate"] == "PASSED"
    assert report["data_snapshot"]["warmup_bars"] == 0


def test_flagged_candle_in_range_is_refused_and_nothing_is_stored(
    client, auth_headers, instrument, csv_dir, db: Session
):
    _ingest(client, auth_headers, instrument, csv_dir)
    candle = db.scalars(
        select(Candle)
        .where(Candle.instrument_id == instrument.id, Candle.timeframe == "15m")
        .order_by(Candle.ts_utc)
    ).first()
    candle.quality_flags = "GAP"
    db.commit()
    version_id = _version(client, auth_headers, _dsl())
    r = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers)
    assert r.status_code == 422
    assert "BACKTEST_REFUSED" in r.text
    assert client.get(BACKTESTS, headers=auth_headers).json() == []


def test_daily_timeframe_is_refused(client, auth_headers, instrument):
    version_id = _version(client, auth_headers, _dsl(timeframe="1d"))
    r = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers)
    assert r.status_code == 422
    assert "BACKTEST_REFUSED" in r.text


def test_trailing_stop_runs_and_is_reproducible(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    dsl = _dsl(trailing_stop={"enabled": True, "method": "percent", "value": "1"})
    version_id = _version(client, auth_headers, dsl)
    first = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers)
    again = client.post(BACKTESTS, json=_body(version_id, instrument), headers=auth_headers)
    assert first.status_code == 200, first.text
    assert first.json()["result_sha256"] == again.json()["result_sha256"]


def test_runs_are_scoped_to_their_owner(client, auth_headers, instrument, csv_dir, db: Session):
    run = _run(client, auth_headers, instrument, csv_dir)
    other = User(email="other@local", password_hash="not-used")
    db.add(other)
    db.commit()
    db.refresh(other)
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    assert client.get(f"{BACKTESTS}/{run['id']}", headers=other_headers).status_code == 404
    assert client.get(f"{BACKTESTS}/{run['id']}/trades", headers=other_headers).status_code == 404
    assert client.get(f"{BACKTESTS}/{run['id']}/report", headers=other_headers).status_code == 404
    assert client.get(BACKTESTS, headers=other_headers).json() == []

    version_id = run["strategy_version_id"]
    r = client.post(BACKTESTS, json=_body(version_id, instrument), headers=other_headers)
    assert r.status_code == 404


def test_unknown_cost_model_is_rejected(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _dsl())
    r = client.post(
        BACKTESTS, json=_body(version_id, instrument, cost_model="nope"), headers=auth_headers
    )
    assert r.status_code == 422


def test_money_must_be_a_string_not_a_float(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _dsl())
    r = client.post(
        BACKTESTS,
        json=_body(version_id, instrument, initial_capital=100000.0),
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_range_must_be_forward(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    version_id = _version(client, auth_headers, _dsl())
    r = client.post(
        BACKTESTS, json=_body(version_id, instrument, from_ts=TO, to_ts=FROM), headers=auth_headers
    )
    assert r.status_code == 422


def test_backtests_require_auth(client: TestClient):
    assert client.get(BACKTESTS).status_code == 401
