"""Trendline Breaker on the Indian chart: the same model as the MT5 chart, on an instrument's
stored bars, with a From filter and no look past the replay cursor."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.db.models import Candle, Instrument
from app.strategies.trendline_breaker import TlbBar, TlbParams, run
from tests.test_mt5_tlb import load_fixture

PATH = "/api/v1/models/trendline-breaker"
TICK = Decimal("0.05")


def iso(bar: TlbBar) -> str:
    return datetime.fromtimestamp(bar.time, UTC).isoformat()


@pytest.fixture
def stock(db: Session) -> tuple[Instrument, list[TlbBar]]:
    """A real (not sample) NSE stock with 800 stored one-minute bars."""
    instrument = Instrument(
        symbol="TLBSTOCK",
        exchange="NSE",
        segment="EQ",
        name="TLB stock",
        tick_size=TICK,
        data_source="scrip_master",
    )
    db.add(instrument)
    db.flush()
    series = load_fixture()[-800:]
    db.add_all(
        Candle(
            instrument_id=instrument.id,
            timeframe="1m",
            ts_utc=datetime.fromtimestamp(b.time, UTC),
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=Decimal(100),
            quality_flags="",
        )
        for b in series
    )
    db.commit()
    return instrument, series


def test_the_indian_route_runs_the_same_model_on_the_instruments_bars(client, auth_headers, stock):
    instrument, series = stock
    got = client.get(
        PATH,
        params={"instrument_id": instrument.id, "timeframe": "1m", "bars": 800},
        headers=auth_headers,
    )
    assert got.status_code == 200, got.text
    body = got.json()
    direct = run(series, TICK, TlbParams())
    assert body["hash"] == direct.digest() and body["bars"] == 800
    assert body["price"] == "last" and body["symbol"] == "TLBSTOCK" and body["from"] is None
    assert len(body["segments"]) == len(direct.segments) > 0
    assert body["markers"], "the fixture has entries and exits"
    assert all(len(s["from_price"].split(".")[-1]) <= 2 for s in body["segments"])  # tick 0.05


def test_from_leaves_out_what_came_before_and_the_model_still_reads_every_bar(
    client, auth_headers, stock
):
    instrument, series = stock
    base = {"instrument_id": instrument.id, "timeframe": "1m", "bars": 800}
    everything = client.get(PATH, params=base, headers=auth_headers).json()
    start = series[400]
    part = client.get(PATH, params={**base, "from": iso(start)}, headers=auth_headers).json()
    assert part["hash"] == everything["hash"] and part["bars"] == 800
    assert part["from"] == iso(start)
    assert part["markers"] == [m for m in everything["markers"] if m["epoch"] >= start.time]
    assert part["segments"] == [s for s in everything["segments"] if s["to_epoch"] >= start.time]
    assert 0 < len(part["markers"]) < len(everything["markers"])


def test_to_is_the_replay_cursor_and_nothing_later_is_read(client, auth_headers, stock):
    instrument, series = stock
    part = client.get(
        PATH,
        params={"instrument_id": instrument.id, "timeframe": "1m", "to": iso(series[500])},
        headers=auth_headers,
    ).json()
    assert part["last"] == iso(series[500]) and part["bars"] == 501
    assert part["hash"] == run(series[:501], TICK, TlbParams()).digest()
    assert all(m["epoch"] <= series[500].time for m in part["markers"] + part["events"])


def test_the_indian_route_refuses_bad_requests(client, auth_headers, stock, db):
    instrument, series = stock
    ask = lambda **p: client.get(  # noqa: E731
        PATH, params={"instrument_id": instrument.id, "timeframe": "1m", **p}, headers=auth_headers
    )
    assert ask(direction="sideways").status_code == 422
    assert ask(risk_reward="0").status_code == 422
    assert ask(bars=20_001).status_code == 422
    assert ask(**{"from": iso(series[500]), "to": iso(series[400])}).status_code == 422
    one_minute = {"timeframe": "1m"}
    signed_out = client.get(PATH, params={"instrument_id": instrument.id, **one_minute})
    assert signed_out.status_code == 401
    missing = client.get(PATH, params={"instrument_id": "nope", **one_minute}, headers=auth_headers)
    assert missing.status_code == 404
    instrument.tick_size = Decimal(0)
    db.commit()
    assert ask().status_code == 422
