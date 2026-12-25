"""Positive options backtest through the API: in_fno_v1 accepted, itemized F&O costs, expiry
settlement, reproducible hash."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.db.models import Instrument

API = "/api/v1"
STRATEGIES = f"{API}/strategies"
BACKTESTS = f"{API}/backtests"
IST = ZoneInfo("Asia/Kolkata")

# The synthetic underlying history ends at the last completed session before "now" (D53), so the
# clock is pinned. The window covers Mon 26 to Thu 29 Oct 2026; 29 Oct is a NIFTY weekly expiry
# (Thursday). The pinned date was chosen by probing expiry Thursdays: this one holds the ATM call
# to expiry without an earlier stop-out.
# Fixture choice, not a result: other weeks on the same synthetic path stop out first.
FIXED_NOW = datetime(2026, 10, 30, 12, 0, tzinfo=UTC)
FROM = "2026-10-26T00:00:00+05:30"
TO = "2026-10-29T23:59:59+05:30"
EXPIRY_DAY = "2026-10-29"


def _close_above(const: str) -> dict:
    condition = {"type": "compare", "left": "close", "op": ">", "right": {"const": const}}
    return {"type": "group", "op": "AND", "conditions": [condition]}


def _atm_ce_dsl() -> dict:
    """Buy one NIFTY ATM call on the current week's expiry. Exit never fires, so the position runs
    to expiry."""
    return {
        "dsl_schema_version": "1.2",
        "meta": {"name": "atm ce"},
        "context": {"timeframe": "15m"},
        "indicators": [],
        "entry": _close_above("0"),
        "exit": _close_above("1000000"),
        "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
        },
    }


def _body(version_id: str, instrument_id: str) -> dict:
    return {
        "strategy_version_id": version_id,
        "instrument_id": instrument_id,
        "from_ts": FROM,
        "to_ts": TO,
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
    }


def test_atm_call_backtest_runs_under_in_fno_v1_and_settles_at_expiry(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    db.add(Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50"))
    db.commit()
    nifty = db.query(Instrument).filter_by(symbol="NIFTY 50").one()
    sid = client.post(STRATEGIES, json={"name": "atm-ce"}, headers=auth_headers).json()["id"]
    version = client.post(
        f"{STRATEGIES}/{sid}/versions", json={"dsl_json": _atm_ce_dsl()}, headers=auth_headers
    )
    assert version.status_code == 200, version.text
    body = _body(version.json()["id"], nifty.id)

    r = client.post(BACKTESTS, json=body, headers=auth_headers)
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "SUCCEEDED"
    assert run["cost_model"]["model_id"] == "in_fno_v1"
    # The index bars of a modelled run are built in memory; the result must still say so.
    assert run["data_snapshot"]["bar_source"] == "synthetic"
    assert len(run["result_sha256"]) == 64

    items = run["costs_itemized"]
    components = {k: Decimal(v) for k, v in items.items() if k != "total"}
    assert len(components) > 1, "F&O costs must be itemized, not a single lump"
    assert sum(components.values()) == Decimal(items["total"])

    trades = client.get(f"{BACKTESTS}/{run['id']}/trades", headers=auth_headers).json()
    assert trades, "the ATM call should open a position inside the window"
    assert sum(Decimal(t["costs"]) for t in trades) == Decimal(items["total"])
    expiry_exits = [t for t in trades if t["exit_reason"] == "EXPIRY"]
    assert expiry_exits, "the position is held to expiry, so it must be settled there"
    for t in expiry_exits:
        exit_day = (
            datetime.fromisoformat(t["exit_ts"].replace("Z", "+00:00")).astimezone(IST).date()
        )
        assert exit_day.isoformat() == EXPIRY_DAY

    rerun = client.post(BACKTESTS, json=body, headers=auth_headers).json()
    assert rerun["result_sha256"] == run["result_sha256"]
