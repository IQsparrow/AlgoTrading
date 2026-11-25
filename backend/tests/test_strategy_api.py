"""Strategy API (docs/05): auth, validation, immutable versions, owner scoping, and replay signal
cutoff."""

from __future__ import annotations

import copy
from datetime import date, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.data.sample import synthetic_bars, write_csv
from app.db.models import User
from app.strategies.templates import list_templates

API = "/api/v1"
STRATEGIES = f"{API}/strategies"


def _template() -> dict:
    return copy.deepcopy(list_templates()[0]["dsl_json"])


def _create_strategy(client: TestClient, headers, name: str = "EMA cross") -> str:
    r = client.post(STRATEGIES, json={"name": name}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _save_version(client: TestClient, headers, strategy_id: str, dsl: dict):
    return client.post(
        f"{STRATEGIES}/{strategy_id}/versions", json={"dsl_json": dsl}, headers=headers
    )


def test_templates_require_auth(client: TestClient):
    assert client.get(f"{API}/strategy-templates").status_code == 401


def test_templates_include_ema_cross_rsi(client: TestClient, auth_headers):
    r = client.get(f"{API}/strategy-templates", headers=auth_headers)
    assert r.status_code == 200
    assert "ema_cross_rsi" in [t["id"] for t in r.json()]


def test_validate_returns_errors_by_path(client: TestClient, auth_headers):
    raw = _template()
    raw["risk"]["stop_loss"]["value"] = 1.5
    r = client.post(f"{STRATEGIES}/validate", json={"dsl_json": raw}, headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["valid"] is False
    assert "risk.stop_loss.value" in [e["path"] for e in body["errors"]]


def test_validate_accepts_template(client: TestClient, auth_headers):
    r = client.post(f"{STRATEGIES}/validate", json={"dsl_json": _template()}, headers=auth_headers)
    assert r.json() == {"valid": True, "errors": []}


def test_save_versions_increment_and_list(client: TestClient, auth_headers):
    sid = _create_strategy(client, auth_headers)
    v1 = _save_version(client, auth_headers, sid, _template())
    v2 = _save_version(client, auth_headers, sid, _template())
    assert v1.status_code == 200 and v2.status_code == 200
    assert (v1.json()["version_int"], v2.json()["version_int"]) == (1, 2)
    assert v1.json()["dsl_schema_version"] == "1.0"
    versions = client.get(f"{STRATEGIES}/{sid}/versions", headers=auth_headers).json()
    assert [v["version_int"] for v in versions] == [1, 2]
    got = client.get(f"{STRATEGIES}/{sid}/versions/2", headers=auth_headers).json()
    assert got["dsl_json"]["meta"]["name"] == "EMA 9/21 cross + RSI 14"


def test_invalid_dsl_is_rejected_and_not_stored(client: TestClient, auth_headers):
    sid = _create_strategy(client, auth_headers)
    raw = _template()
    raw["indicators"][0]["id"] = "close"
    r = _save_version(client, auth_headers, sid, raw)
    assert r.status_code == 422
    assert "error" in r.json()
    assert client.get(f"{STRATEGIES}/{sid}/versions", headers=auth_headers).json() == []


def test_versions_are_immutable(client: TestClient, auth_headers):
    sid = _create_strategy(client, auth_headers)
    _save_version(client, auth_headers, sid, _template())
    r = client.put(
        f"{STRATEGIES}/{sid}/versions/1", json={"dsl_json": _template()}, headers=auth_headers
    )
    assert r.status_code == 405
    r = client.delete(f"{STRATEGIES}/{sid}/versions/1", headers=auth_headers)
    assert r.status_code == 405


def test_strategy_is_scoped_to_its_owner(client: TestClient, auth_headers, db: Session, user: User):
    sid = _create_strategy(client, auth_headers)
    _save_version(client, auth_headers, sid, _template())

    other = User(email="other@local", password_hash="not-used")
    db.add(other)
    db.commit()
    db.refresh(other)
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    assert client.get(f"{STRATEGIES}/{sid}/versions", headers=other_headers).status_code == 404
    assert client.get(f"{STRATEGIES}/{sid}/versions/1", headers=other_headers).status_code == 404
    assert client.get(STRATEGIES, headers=other_headers).json() == []


def test_unknown_strategy_or_version_is_not_found(client: TestClient, auth_headers):
    assert client.get(f"{STRATEGIES}/nope/versions", headers=auth_headers).status_code == 404
    sid = _create_strategy(client, auth_headers)
    assert client.get(f"{STRATEGIES}/{sid}/versions/9", headers=auth_headers).status_code == 404


def test_signals_are_stable_as_the_replay_cursor_advances(
    client, auth_headers, instrument, csv_dir
):
    write_csv(csv_dir / "TESTSYM_15m.csv", synthetic_bars("TESTSYM", "15m", date(2025, 11, 24), 10))
    job = client.post(
        f"{API}/data/ingest",
        json={
            "source": "csv",
            "instrument_id": instrument.id,
            "timeframe": "15m",
            "from": "2025-11-01T00:00:00+05:30",
            "to": "2026-01-31T00:00:00+05:30",
        },
        headers=auth_headers,
    ).json()
    assert job["status"] == "SUCCEEDED"

    dsl = _template()
    dsl["entry"]["conditions"] = [dsl["entry"]["conditions"][0]]  # crossover only, so signals occur
    sid = _create_strategy(client, auth_headers)
    version = _save_version(client, auth_headers, sid, dsl).json()["version_int"]
    url = f"{STRATEGIES}/{sid}/versions/{version}/signals"

    full = client.get(url, params={"instrument_id": instrument.id}, headers=auth_headers)
    assert full.status_code == 200
    all_signals = full.json()["signals"]
    assert all_signals, "expected crossover signals in the synthetic series"
    assert full.json()["timeframe"] == "15m"

    cutoffs = [
        all_signals[0]["ts"],
        all_signals[len(all_signals) // 2]["ts"],
        all_signals[-1]["ts"],
    ]
    for cutoff in cutoffs:
        part = client.get(
            url, params={"instrument_id": instrument.id, "to": cutoff}, headers=auth_headers
        ).json()["signals"]
        cut_dt = datetime.fromisoformat(cutoff)
        expected = [
            (s["ts"], s["type"]) for s in all_signals if datetime.fromisoformat(s["ts"]) <= cut_dt
        ]
        assert [(s["ts"], s["type"]) for s in part] == expected


def test_signals_require_known_instrument(client: TestClient, auth_headers):
    sid = _create_strategy(client, auth_headers)
    version = _save_version(client, auth_headers, sid, _template()).json()["version_int"]
    url = f"{STRATEGIES}/{sid}/versions/{version}/signals"
    r = client.get(url, params={"instrument_id": "missing"}, headers=auth_headers)
    assert r.status_code == 404
