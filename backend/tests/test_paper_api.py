"""Paper API (M6, docs/05, docs/07 Part B): end-to-end on SQLite. Covers lifecycle, idempotency,
restart equivalence, kill switch, data-quality halt, reconciliation, refusals, and ownership."""

from __future__ import annotations

import copy
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.db.models import Candle, Instrument, User
from app.strategies.engine import Bar

API = "/api/v1"
STRATEGIES = f"{API}/strategies"
PAPER = f"{API}/paper"
FROM = "2026-01-05T09:15:00+05:30"
DAYS = (
    datetime(2026, 1, 5, 3, 45, tzinfo=UTC),
    datetime(2026, 1, 6, 3, 45, tzinfo=UTC),
    datetime(2026, 1, 7, 3, 45, tzinfo=UTC),
)
STEP = timedelta(minutes=15)
PER_DAY = 25


def _dsl(timeframe: str = "15m") -> dict:
    """Long on every bar; exits only via stop, target, and the MIS square-off."""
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
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "10"},
            "stop_loss": {"method": "percent", "value": "1.5"},
            "target": {"method": "rr", "value": "2"},
            "trailing_stop": {"enabled": False},
        },
    }


def _version(client: TestClient, headers, dsl: dict) -> str:
    sid = client.post(STRATEGIES, json={"name": "paper"}, headers=headers).json()["id"]
    r = client.post(
        f"{STRATEGIES}/{sid}/versions", json={"dsl_json": copy.deepcopy(dsl)}, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _market(days: int = 3, seed: int = 7) -> list[Bar]:
    rng = random.Random(seed)
    price = Decimal("100")
    bars: list[Bar] = []
    for d in range(days):
        for k in range(PER_DAY):
            o = price
            c = max(Decimal("1"), o + Decimal(str(round(rng.uniform(-1.5, 1.5), 2))))
            h = max(o, c) + Decimal(str(round(rng.uniform(0, 0.9), 2)))
            lo = min(o, c) - Decimal(str(round(rng.uniform(0, 0.9), 2)))
            bars.append(
                Bar(ts=DAYS[d] + STEP * k, open=o, high=h, low=lo, close=c, volume=Decimal("1000"))
            )
            price = c
    return bars


def _insert(
    db: Session, instrument: Instrument, bars: list[Bar], flags: dict[int, str] | None = None
) -> None:
    flags = flags or {}
    for i, b in enumerate(bars):
        db.add(
            Candle(
                instrument_id=instrument.id,
                timeframe="15m",
                ts_utc=b.ts,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                quality_flags=flags.get(i, ""),
            )
        )
    db.commit()


def _account(client: TestClient, headers, name: str = "Paper A") -> str:
    r = client.post(f"{PAPER}/accounts", json={"name": name, "capital": "100000"}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _deploy(
    client: TestClient, headers, account_id: str, version_id: str, instrument: Instrument
) -> dict:
    r = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": instrument.id,
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return r.json()


def _step(client: TestClient, headers, deployment_id: str) -> dict:
    r = client.post(f"{PAPER}/deployments/{deployment_id}/step", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _get(client: TestClient, headers, path: str):
    r = client.get(f"{PAPER}{path}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_new_account_is_seeded_with_capital_and_reconciles(client: TestClient, auth_headers):
    account_id = _account(client, auth_headers)
    view = _get(client, auth_headers, f"/accounts/{account_id}")
    assert Decimal(view["cash"]) == Decimal("100000")
    assert Decimal(view["equity"]) == Decimal("100000")
    assert view["kill_switch"] is False
    assert _get(client, auth_headers, f"/accounts/{account_id}/reconciliation")["status"] == "OK"


def test_deployment_steps_into_paper_trades_that_reconcile(client, auth_headers, instrument, db):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)

    result = _step(client, auth_headers, dep["id"])
    assert result["bars_used"] == 75
    assert result["processed"] > 0
    assert result["data_halted_at"] is None

    orders = _get(client, auth_headers, f"/accounts/{account_id}/orders")
    buys = [o for o in orders if o["side"] == "BUY" and o["status"] == "FILLED"]
    sells = [o for o in orders if o["side"] == "SELL" and o["status"] == "FILLED"]
    assert len(sells) >= 2, "at least one closed trade per completed session"
    assert len(buys) - len(sells) in (0, 1), "at most the final session can remain open"

    detail = _get(client, auth_headers, f"/orders/{buys[0]['id']}")
    assert [e["event_type"] for e in detail["events"]] == ["CREATED", "RISK_APPROVED", "FILLED"]
    assert len(detail["executions"]) == 1

    assert _get(client, auth_headers, f"/accounts/{account_id}/reconciliation")["status"] == "OK"
    view = _get(client, auth_headers, f"/accounts/{account_id}")
    ledger = _get(client, auth_headers, f"/accounts/{account_id}/ledger")
    assert Decimal(view["cash"]) == Decimal(ledger[-1]["balance_after"])

    deployments = _get(client, auth_headers, f"/accounts/{account_id}/deployments")
    assert deployments[0]["cursor_ts"] is not None


def test_repeat_step_with_no_new_bars_places_no_orders(client, auth_headers, instrument, db):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    _step(client, auth_headers, dep["id"])
    before = len(_get(client, auth_headers, f"/accounts/{account_id}/orders"))

    again = _step(client, auth_headers, dep["id"])
    assert again["processed"] == 0
    assert again["filled"] == 0
    assert again["rejected"] == 0
    assert len(_get(client, auth_headers, f"/accounts/{account_id}/orders")) == before


def test_day_by_day_feed_matches_one_full_step(client, auth_headers, instrument, db):
    second = Instrument(symbol="TESTSYM2", exchange="NSE", segment="EQ", name="Second Symbol")
    db.add(second)
    db.commit()
    db.refresh(second)
    bars = _market()
    _insert(db, instrument, bars)
    _insert(db, second, bars[:PER_DAY])
    version_id = _version(client, auth_headers, _dsl())

    whole_id = _account(client, auth_headers, "Whole")
    _step(
        client, auth_headers, _deploy(client, auth_headers, whole_id, version_id, instrument)["id"]
    )

    chunked_id = _account(client, auth_headers, "Chunked")
    dep = _deploy(client, auth_headers, chunked_id, version_id, second)
    _step(client, auth_headers, dep["id"])
    _insert(db, second, bars[PER_DAY : 2 * PER_DAY])
    _step(client, auth_headers, dep["id"])
    _insert(db, second, bars[2 * PER_DAY :])
    _step(client, auth_headers, dep["id"])

    whole_ledger = [r["amount"] for r in _get(client, auth_headers, f"/accounts/{whole_id}/ledger")]
    chunked_ledger = [
        r["amount"] for r in _get(client, auth_headers, f"/accounts/{chunked_id}/ledger")
    ]
    assert whole_ledger == chunked_ledger
    assert len(whole_ledger) > 1
    assert _get(client, auth_headers, f"/accounts/{chunked_id}/reconciliation")["status"] == "OK"


def test_kill_switch_blocks_new_entries_and_records_the_rule(client, auth_headers, instrument, db):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    r = client.post(
        f"{PAPER}/accounts/{account_id}/kill-switch", json={"enabled": True}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["kill_switch"] is True

    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    result = _step(client, auth_headers, dep["id"])
    assert result["filled"] == 0
    assert result["blocked"] > 0
    assert _get(client, auth_headers, f"/accounts/{account_id}/orders") == []
    rules = {e["rule"] for e in _get(client, auth_headers, f"/accounts/{account_id}/risk-events")}
    assert "KILL_SWITCH" in rules
    assert _get(client, auth_headers, f"/accounts/{account_id}")["kill_switch"] is True


def test_blocking_data_flag_halts_once_and_is_recorded_once(client, auth_headers, instrument, db):
    _insert(db, instrument, _market(), flags={30: "GAP"})
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)

    first = _step(client, auth_headers, dep["id"])
    assert first["data_halted_at"] is not None
    second = _step(client, auth_headers, dep["id"])
    assert second["data_halted_at"] == first["data_halted_at"]
    halts = [
        e
        for e in _get(client, auth_headers, f"/accounts/{account_id}/risk-events")
        if e["rule"] == "DATA_QUALITY"
    ]
    assert len(halts) == 1
    assert halts[0]["decision"] == "HALT"


def test_duplicate_deployment_on_the_same_instrument_is_refused(client, auth_headers, instrument):
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    _deploy(client, auth_headers, account_id, version_id, instrument)
    r = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": instrument.id,
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422
    error = r.json()["error"]
    assert error["code"] == "DUPLICATE_DEPLOYMENT" and error["details"]["deployment_id"]


def test_daily_timeframe_is_refused_for_paper_trading(client, auth_headers, instrument):
    version_id = _version(client, auth_headers, _dsl(timeframe="1d"))
    account_id = _account(client, auth_headers)
    r = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": instrument.id,
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_another_user_cannot_see_or_change_the_account(
    client, auth_headers, db: Session, instrument
):
    other = User(email="other@local", password_hash="not-used-in-these-tests")
    db.add(other)
    db.commit()
    db.refresh(other)
    other_headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)

    assert client.get(f"{PAPER}/accounts/{account_id}", headers=other_headers).status_code == 404
    assert (
        client.get(f"{PAPER}/accounts/{account_id}/orders", headers=other_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"{PAPER}/accounts/{account_id}/kill-switch",
            json={"enabled": True},
            headers=other_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(f"{PAPER}/deployments/{dep['id']}/step", headers=other_headers).status_code
        == 404
    )
    assert _get(client, auth_headers, f"/accounts/{account_id}")["kill_switch"] is False
