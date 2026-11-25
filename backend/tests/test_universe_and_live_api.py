"""Universe parsing/upsert and the auto-provisioning + live API routes."""

from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.data.universe import index_specs, parse_nse_equity_list, upsert_instruments
from app.db.models import Candle, Instrument

EQUITY_LIST = (
    "SYMBOL, NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, "
    "FACE VALUE\n"
    "RELIANCE, Reliance Industries Limited, EQ, 29-NOV-1995, 10, 1, INE002A01018, 10\n"
    "IFCI, IFCI Limited, BE, 01-JAN-1990, 10, 1, INE039A01010, 10\n"
    "TCS, Tata Consultancy Services Limited, EQ, 25-AUG-2004, 1, 1, INE467B01029, 1\n"
)


def test_parse_keeps_eq_series_only():
    specs = parse_nse_equity_list(EQUITY_LIST)
    assert [s.symbol for s in specs] == ["RELIANCE", "TCS"]
    reliance = specs[0]
    assert reliance.name == "Reliance Industries Limited"
    assert reliance.segment == "EQ"
    assert reliance.isin == "INE002A01018"
    assert reliance.lot_size == 1


def test_upsert_is_idempotent(db: Session):
    specs = parse_nse_equity_list(EQUITY_LIST) + index_specs()
    assert upsert_instruments(db, specs) == (len(specs), 0)
    assert upsert_instruments(db, specs) == (0, 0)
    assert db.scalar(select(func.count()).select_from(Instrument)) == len(specs)


def test_upsert_updates_changed_fields(db: Session):
    specs = parse_nse_equity_list(EQUITY_LIST)
    upsert_instruments(db, specs)
    renamed = [replace(specs[0], name="Reliance Industries Ltd")] + specs[1:]
    assert upsert_instruments(db, renamed) == (0, 1)
    row = db.scalar(select(Instrument).where(Instrument.symbol == "RELIANCE"))
    assert row.name == "Reliance Industries Ltd"


def test_candles_auto_provision_every_timeframe(
    client: TestClient, auth_headers, instrument: Instrument
):
    for timeframe in ("1m", "5m", "15m", "60m", "1d"):
        r = client.get(
            f"/api/v1/candles?instrument_id={instrument.id}&timeframe={timeframe}&limit=10",
            headers=auth_headers,
        )
        assert r.status_code == 200, timeframe
        rows = r.json()
        assert rows, timeframe
        assert len(rows[0]) == 8


def test_provisioning_is_not_repeated(
    client: TestClient, auth_headers, instrument: Instrument, db: Session
):
    url = f"/api/v1/candles?instrument_id={instrument.id}&timeframe=1d&limit=5"
    client.get(url, headers=auth_headers)
    first = db.scalar(select(func.count()).select_from(Candle))
    client.get(url, headers=auth_headers)
    assert db.scalar(select(func.count()).select_from(Candle)) == first


def test_live_endpoint_shape(client: TestClient, auth_headers, instrument: Instrument):
    r = client.get(
        f"/api/v1/live/candles?instrument_id={instrument.id}&timeframe=1m&limit=20",
        headers=auth_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"timeframe", "data_sources", "market_open", "as_of", "rows"}
    assert body["timeframe"] == "1m"
    assert body["data_sources"] == ["synthetic"]
    assert isinstance(body["market_open"], bool)
    assert 0 < len(body["rows"]) <= 20
    assert len(body["rows"][0]) == 8


def test_live_endpoint_requires_auth(client: TestClient, instrument: Instrument):
    r = client.get(f"/api/v1/live/candles?instrument_id={instrument.id}&timeframe=1m")
    assert r.status_code == 401


def test_live_endpoint_unknown_instrument(client: TestClient, auth_headers):
    r = client.get(
        "/api/v1/live/candles?instrument_id=00000000-0000-0000-0000-000000000000&timeframe=1m",
        headers=auth_headers,
    )
    assert r.status_code == 404


def test_synthetic_ingest_source_is_accepted(
    client: TestClient, auth_headers, instrument: Instrument
):
    body = {
        "source": "synthetic",
        "instrument_id": str(instrument.id),
        "timeframe": "1d",
        "from": "2000-01-01T00:00:00+05:30",
        "to": "2100-01-01T00:00:00+05:30",
    }
    r = client.post("/api/v1/data/ingest", json=body, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "SUCCEEDED"
