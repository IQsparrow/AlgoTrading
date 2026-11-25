"""API tests: auth, instruments, candles query shape, ingest endpoints."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.data.sample import synthetic_bars, write_csv
from app.db.models import Instrument

INGEST_URL = "/api/v1/data/ingest"


def _ingest_body(instrument_id: str, timeframe: str = "1d", source: str = "csv") -> dict:
    return {
        "source": source,
        "instrument_id": instrument_id,
        "timeframe": timeframe,
        "from": "2025-11-01T00:00:00+05:30",
        "to": "2026-01-31T00:00:00+05:30",
    }


def test_market_routes_require_auth(client: TestClient, instrument: Instrument):
    assert client.get("/api/v1/instruments").status_code == 401
    assert (
        client.get(f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d").status_code == 401
    )
    assert client.post(INGEST_URL, json=_ingest_body(instrument.id)).status_code == 401


def test_list_instruments_filters(client, auth_headers, db: Session, instrument):
    db.add(Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty"))
    db.commit()

    eq = client.get("/api/v1/instruments?segment=eq", headers=auth_headers).json()
    assert [i["symbol"] for i in eq] == ["TESTSYM"]
    assert eq[0]["tick_size"] == "0.050000"  # Numeric(20,6) serialized as a string

    by_q = client.get("/api/v1/instruments?q=nifty", headers=auth_headers).json()
    assert [i["symbol"] for i in by_q] == ["NIFTY 50"]


def test_get_instrument_404(client, auth_headers):
    r = client.get("/api/v1/instruments/does-not-exist", headers=auth_headers)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_ingest_then_query_candles(client, auth_headers, instrument, csv_dir):
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), 5))

    job = client.post(INGEST_URL, json=_ingest_body(instrument.id), headers=auth_headers).json()
    assert job["status"] == "SUCCEEDED"
    assert job["rows_ingested"] == 5
    assert job["quality_report"]["rows_clean"] == 5

    fetched = client.get(f"{INGEST_URL}/{job['id']}", headers=auth_headers).json()
    assert fetched["id"] == job["id"]
    assert fetched["status"] == "SUCCEEDED"

    rows = client.get(
        f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d",
        headers=auth_headers,
    ).json()
    assert len(rows) == 5
    timestamps = [r[0] for r in rows]
    assert timestamps == sorted(timestamps)  # ascending
    for row in rows:
        assert len(row) == 8  # [ts, o, h, l, c, v, oi, flags]
        assert row[6] is None  # no open interest for equity
        assert isinstance(row[7], list)
        for price in row[1:6]:
            assert isinstance(price, str)  # money is never a JSON float
            assert Decimal(price) >= 0


def test_candles_latest_limit_returns_most_recent_ascending(
    client, auth_headers, instrument, csv_dir
):
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), 5))
    client.post(INGEST_URL, json=_ingest_body(instrument.id), headers=auth_headers)

    rows = client.get(
        f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d&limit=2",
        headers=auth_headers,
    ).json()
    assert len(rows) == 2
    assert rows[0][0] < rows[1][0]
    # Last bar is Nov 28 IST midnight, i.e. Nov 27 18:30 UTC.
    assert rows[1][0].startswith("2025-11-27T18:30")


def test_candles_forward_window_from_to(client, auth_headers, instrument, csv_dir):
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), 5))
    client.post(INGEST_URL, json=_ingest_body(instrument.id), headers=auth_headers)

    rows = client.get(
        f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d"
        "&from=2025-11-25T00:00:00%2B05:30&to=2025-11-27T23:59:00%2B05:30",
        headers=auth_headers,
    ).json()
    assert len(rows) == 3  # 25th, 26th, 27th


def test_candles_reject_inverted_window(client, auth_headers, instrument):
    r = client.get(
        f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d"
        "&from=2026-01-02T00:00:00%2B05:30&to=2026-01-01T00:00:00%2B05:30",
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_candles_unknown_instrument_404(client, auth_headers):
    r = client.get("/api/v1/candles?instrument_id=nope&timeframe=1d", headers=auth_headers)
    assert r.status_code == 404


def test_candles_reject_unknown_timeframe(client, auth_headers, instrument):
    r = client.get(
        f"/api/v1/candles?instrument_id={instrument.id}&timeframe=2h", headers=auth_headers
    )
    assert r.status_code == 422


def test_ingest_rejects_inverted_window(client, auth_headers, instrument):
    body = _ingest_body(instrument.id)
    body["from"], body["to"] = body["to"], body["from"]
    r = client.post(INGEST_URL, json=body, headers=auth_headers)
    assert r.status_code == 422


def test_ingest_rejects_unknown_source(client, auth_headers, instrument):
    r = client.post(
        INGEST_URL, json=_ingest_body(instrument.id, source="yahoo"), headers=auth_headers
    )
    assert r.status_code == 422


def test_ingest_unknown_instrument_404(client, auth_headers):
    r = client.post(INGEST_URL, json=_ingest_body("nope"), headers=auth_headers)
    assert r.status_code == 404


def test_failed_ingest_returns_failed_job(client, auth_headers, instrument, csv_dir):
    r = client.post(INGEST_URL, json=_ingest_body(instrument.id), headers=auth_headers)
    assert r.status_code == 200
    job = r.json()
    assert job["status"] == "FAILED"
    assert "no CSV data" in job["error"]


def test_unknown_job_404(client, auth_headers):
    assert client.get(f"{INGEST_URL}/missing", headers=auth_headers).status_code == 404
