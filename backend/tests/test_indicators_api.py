"""API tests for GET /api/v1/indicators: auth, shape, validation, and the `to` no-look-ahead
cutoff."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from app.data.sample import synthetic_bars, write_csv

INGEST_URL = "/api/v1/data/ingest"
IND_URL = "/api/v1/indicators"


def _ingest(client: TestClient, auth_headers, instrument, csv_dir, days: int = 10) -> None:
    write_csv(csv_dir / "TESTSYM_1d.csv", synthetic_bars("TESTSYM", "1d", date(2025, 11, 24), days))
    body = {
        "source": "csv",
        "instrument_id": instrument.id,
        "timeframe": "1d",
        "from": "2025-11-01T00:00:00+05:30",
        "to": "2026-01-31T00:00:00+05:30",
    }
    job = client.post(INGEST_URL, json=body, headers=auth_headers).json()
    assert job["status"] == "SUCCEEDED"


def _indicator(client: TestClient, auth_headers, instrument, **query):
    params = {"instrument_id": instrument.id, "timeframe": "1d", **query}
    return client.get(IND_URL, params=params, headers=auth_headers)


def test_indicators_require_auth(client: TestClient, instrument):
    r = client.get(
        IND_URL, params={"instrument_id": instrument.id, "timeframe": "1d", "name": "EMA"}
    )
    assert r.status_code == 401


def test_ema_response_shape_and_warmup(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    r = _indicator(client, auth_headers, instrument, name="EMA", period=3)
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "EMA"
    assert body["params"] == {"period": 3}
    rows = body["series"]["value"]
    assert len(rows) == 10
    assert rows[0][1] is None and rows[1][1] is None  # warm-up
    assert rows[2][1] is not None and isinstance(rows[2][1], str)  # Decimal serialized as string
    timestamps = [row[0] for row in rows]
    assert timestamps == sorted(timestamps)


def test_default_params_are_filled_in(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    body = _indicator(client, auth_headers, instrument, name="RSI").json()
    assert body["params"] == {"period": 14}
    assert all(row[1] is None for row in body["series"]["value"])  # 10 bars < 14 warm-up


def test_macd_returns_three_series(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    body = _indicator(
        client, auth_headers, instrument, name="MACD", fast=3, slow=5, signal=2
    ).json()
    assert set(body["series"]) == {"macd", "signal", "histogram"}
    assert body["params"] == {"fast": 3, "slow": 5, "signal": 2}


def test_vwap_needs_no_params(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    body = _indicator(client, auth_headers, instrument, name="VWAP").json()
    assert body["params"] == {}
    assert len(body["series"]["value"]) == 10


def test_to_cutoff_never_returns_future_bars(client, auth_headers, instrument, csv_dir):
    """Replay safety: values up to a cursor match the full run and no bar after the cursor
    appears."""
    _ingest(client, auth_headers, instrument, csv_dir)
    candles = client.get(
        "/api/v1/candles",
        params={"instrument_id": instrument.id, "timeframe": "1d"},
        headers=auth_headers,
    ).json()
    cursor = candles[5][0]  # cursor on the 6th bar

    full = _indicator(client, auth_headers, instrument, name="EMA", period=3).json()["series"][
        "value"
    ]
    cut = _indicator(client, auth_headers, instrument, name="EMA", period=3, to=cursor).json()[
        "series"
    ]["value"]

    assert len(cut) == 6
    assert all(row[0] <= cursor for row in cut)
    assert cut == full[:6]


def test_invalid_requests_return_422(client, auth_headers, instrument, csv_dir):
    _ingest(client, auth_headers, instrument, csv_dir)
    assert _indicator(client, auth_headers, instrument, name="BOGUS").status_code == 422
    assert _indicator(client, auth_headers, instrument, name="EMA", period=0).status_code == 422
    assert _indicator(client, auth_headers, instrument, name="EMA", fast=3).status_code == 422
    assert (
        _indicator(client, auth_headers, instrument, name="MACD", fast=9, slow=5).status_code == 422
    )


def test_unknown_instrument_404(client, auth_headers):
    r = client.get(
        IND_URL,
        params={"instrument_id": "does-not-exist", "timeframe": "1d", "name": "EMA"},
        headers=auth_headers,
    )
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"
