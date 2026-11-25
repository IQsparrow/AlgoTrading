"""A paper step on a future with no lot-size history is refused with 422 LOT_SIZE (D60)."""

from __future__ import annotations

import copy
import random
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Candle, Instrument
from app.strategies.engine import Bar

API = "/api/v1"
PAPER = f"{API}/paper"
STRATEGIES = f"{API}/strategies"
FROM = "2026-01-05T09:15:00+05:30"
DAYS = (
    datetime(2026, 1, 5, 3, 45, tzinfo=UTC),
    datetime(2026, 1, 6, 3, 45, tzinfo=UTC),
)
STEP = timedelta(minutes=15)


def _dsl() -> dict:
    return {
        "dsl_schema_version": "1.0",
        "meta": {"name": "Always long"},
        "context": {"timeframe": "15m"},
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


def _bars() -> list[Bar]:
    rng = random.Random(7)
    price = Decimal("100")
    out: list[Bar] = []
    for d in DAYS:
        for k in range(25):
            o = price
            c = max(Decimal("1"), o + Decimal(str(round(rng.uniform(-1.5, 1.5), 2))))
            h = max(o, c) + Decimal("0.5")
            lo = min(o, c) - Decimal("0.5")
            out.append(
                Bar(ts=d + STEP * k, open=o, high=h, low=lo, close=c, volume=Decimal("1000"))
            )
            price = c
    return out


def test_paper_step_on_a_future_without_lot_history_is_refused_with_422(
    client: TestClient, auth_headers, db: Session
):
    fut = Instrument(
        symbol="NIFTY-FUT-W-20260108",
        exchange="NFO",
        segment="FUT",
        name="NIFTY FUT",
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 1, 8),
        lot_size=50,
        data_source="synthetic",
    )
    db.add(fut)
    db.commit()
    db.refresh(fut)
    for b in _bars():
        db.add(
            Candle(
                instrument_id=fut.id,
                timeframe="15m",
                ts_utc=b.ts,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                volume=b.volume,
                quality_flags="",
            )
        )
    db.commit()

    account = client.post(
        f"{PAPER}/accounts",
        json={"name": "Paper FUT", "capital": "100000"},
        headers=auth_headers,
    )
    assert account.status_code == 200, account.text
    sid = client.post(STRATEGIES, json={"name": "paper-fut"}, headers=auth_headers).json()["id"]
    version = client.post(
        f"{STRATEGIES}/{sid}/versions",
        json={"dsl_json": copy.deepcopy(_dsl())},
        headers=auth_headers,
    )
    assert version.status_code == 200, version.text

    dep = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account.json()["id"],
            "strategy_version_id": version.json()["id"],
            "instrument_id": fut.id,
            "from_ts": FROM,
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert dep.status_code == 200, dep.text

    r = client.post(f"{PAPER}/deployments/{dep.json()['id']}/step", headers=auth_headers)

    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["rule"] == "LOT_SIZE"
