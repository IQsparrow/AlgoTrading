"""Option chain from stored real data (D61): nothing is estimated, and reading never writes."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.api.fno as fno_api
from app.core.time import IST
from app.db.models import Instrument
from app.fno.rates import dividend_yield, risk_free_rate
from app.live.bars import ClosedMinute
from app.live.master import live_index_instrument
from app.live.quotes import QuoteRules
from app.live.store import write_live_minutes
from app.options.live_chain import build_live_chain, live_expiries
from app.options.pricer import year_fraction
from app.options.pricing import Right, bs_price

pytestmark = pytest.mark.usefixtures("live_spots")

EXPIRY = date(2027, 12, 31)
NOW = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)
MINUTE_START = NOW - timedelta(minutes=1)
RULES = QuoteRules()
SPOT = Decimal("24010")
VOL = Decimal("0.2")


def _option(db: Session, strike: str, right: str, token: str) -> Instrument:
    row = Instrument(
        symbol=f"NIFTY-OPT-{EXPIRY.isoformat()}-{strike}-{right}",
        exchange="NFO",
        segment="OPT",
        name="x",
        underlying_symbol="NIFTY",
        expiry_date=EXPIRY,
        strike=Decimal(strike),
        option_type=right,
        lot_size=50,
        tick_size=Decimal("0.05"),
        instrument_token=token,
        data_source="scrip_master",
        active=True,
    )
    db.add(row)
    db.commit()
    return row


def _minute(
    ts: datetime,
    price: str,
    *,
    bid: str | None = None,
    ask: str | None = None,
    at: datetime | None = None,
) -> ClosedMinute:
    value = Decimal(price)
    return ClosedMinute(
        ts_utc=ts,
        open=value,
        high=value,
        low=value,
        close=value,
        volume=Decimal("1"),
        carried=False,
        bid=None if bid is None else Decimal(bid),
        ask=None if ask is None else Decimal(ask),
        quote_at=at,
    )


def _spot(db: Session) -> None:
    write_live_minutes(db, live_index_instrument(db, "NIFTY"), [_minute(MINUTE_START, str(SPOT))])


def _model_mid(strike: str, right: str) -> Decimal:
    t = year_fraction(NOW, EXPIRY)
    side: Right = "CE" if right == "CE" else "PE"
    return bs_price(SPOT, Decimal(strike), t, risk_free_rate(), dividend_yield("NIFTY"), VOL, side)


def _quoted(db: Session, option: Instrument, mid: Decimal, *, at: datetime) -> None:
    write_live_minutes(
        db,
        option,
        [
            _minute(
                MINUTE_START,
                str(mid),
                bid=str(mid - Decimal("0.5")),
                ask=str(mid + Decimal("0.5")),
                at=at,
            )
        ],
    )


def test_a_usable_quote_gives_market_iv_and_greeks(db: Session):
    _spot(db)
    ce = _option(db, "24000", "CE", "51001")
    _quoted(db, ce, _model_mid("24000", "CE"), at=NOW - timedelta(seconds=5))

    chain = build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES)
    assert chain is not None and chain.atm == Decimal("24000") and chain.spot == SPOT
    row = chain.rows[0]
    assert row.usable and row.bid is not None and row.ask is not None
    assert row.iv is not None and abs(row.iv - VOL) < Decimal("0.002")  # solved from the mid
    assert row.greeks is not None and Decimal("0") < row.greeks.delta < Decimal("1")


def test_a_contract_with_no_quote_shows_no_iv_and_no_greeks(db: Session):
    _spot(db)
    _option(db, "24000", "PE", "51002")

    chain = build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES)
    assert chain is not None
    row = chain.rows[0]
    assert (row.premium, row.bid, row.ask, row.iv, row.greeks) == (None, None, None, None, None)
    assert row.usable is False and row.quote_at is None
    assert row.to_json()["delta"] is None


def test_a_stale_quote_keeps_its_bid_and_ask_but_gives_no_iv(db: Session):
    _spot(db)
    ce = _option(db, "24000", "CE", "51003")
    _quoted(db, ce, _model_mid("24000", "CE"), at=NOW - timedelta(minutes=10))  # limit is 60 s

    row = build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES).rows[0]  # type: ignore[union-attr]
    assert row.bid is not None and row.ask is not None
    assert row.usable is False and row.iv is None and row.greeks is None


def test_a_one_sided_quote_is_not_priced_from_the_mid(db: Session):
    _spot(db)
    ce = _option(db, "24000", "CE", "51004")
    write_live_minutes(
        db, ce, [_minute(MINUTE_START, "100", bid="99", ask=None, at=NOW - timedelta(seconds=5))]
    )
    row = build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES).rows[0]  # type: ignore[union-attr]
    assert row.usable is False and row.iv is None


def test_strikes_far_from_the_atm_are_left_out(db: Session):
    _spot(db)
    _option(db, "24000", "CE", "51005")
    _option(db, "30000", "CE", "51006")  # far outside the chain wings
    chain = build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES)
    assert chain is not None
    assert [format(r.strike, "f") for r in chain.rows] == ["24000.000000"]


def test_there_is_no_chain_before_the_live_index_has_data(db: Session):
    _option(db, "24000", "CE", "51007")
    assert build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES) is None


def test_reading_the_chain_never_creates_the_live_index_row(db: Session):
    _option(db, "24000", "CE", "51008")
    before = db.scalar(select(func.count()).select_from(Instrument))
    build_live_chain(db, "NIFTY", EXPIRY, NOW, RULES)
    assert db.scalar(select(func.count()).select_from(Instrument)) == before


def test_live_expiries_list_real_contracts_only(db: Session):
    _option(db, "24000", "CE", "51009")
    synthetic = Instrument(
        symbol="NIFTY-OPT-SYN",
        segment="OPT",
        underlying_symbol="NIFTY",
        expiry_date=date(2027, 6, 30),
        data_source="synthetic",
        active=True,
    )
    db.add(synthetic)
    db.commit()
    assert live_expiries(db, "NIFTY", date(2026, 11, 26)) == [EXPIRY]
    assert live_expiries(db, "NIFTY", date(2028, 1, 1)) == []


def test_the_live_chain_route_reports_real_data_and_market_iv(
    client: TestClient, auth_headers, db: Session, monkeypatch
):
    monkeypatch.setattr(fno_api, "now_utc", lambda: NOW)
    _spot(db)
    ce = _option(db, "24000", "CE", "51010")
    _quoted(db, ce, _model_mid("24000", "CE"), at=NOW - timedelta(seconds=5))

    url = "/api/v1/fno/chain/live"
    params = {"underlying": "NIFTY", "expiry": EXPIRY.isoformat()}
    body = client.get(url, params=params, headers=auth_headers)
    assert body.status_code == 200, body.text
    data = body.json()
    assert data["iv_source"] == "market" and data["data_source"] == "flattrade_live"
    assert data["atm_strike"] == "24000" and data["rows"][0]["usable"] is True

    listing = client.get(
        "/api/v1/fno/live-expiries", params={"underlying": "NIFTY"}, headers=auth_headers
    )
    assert listing.json()["expiries"] == [EXPIRY.isoformat()]


def test_the_live_chain_route_says_so_when_there_is_no_live_data(client: TestClient, auth_headers):
    # Rewritten (I-2F item 1): was a bare 422 "no live index data"; now a retryable NO_PRICE_YET.
    r = client.get(
        "/api/v1/fno/chain/live",
        params={"underlying": "NIFTY", "expiry": EXPIRY.isoformat()},
        headers=auth_headers,
    )
    assert r.status_code == 503
    error = r.json()["error"]
    assert error["code"] == "NO_PRICE_YET" and "retry in a few seconds" in error["message"]
    assert error["details"]["retry_after_seconds"] == 5


def test_the_synthetic_chain_names_the_atm_strike_and_has_no_bid_ask_oi(
    client: TestClient, auth_headers
):
    r = client.get(
        "/api/v1/fno/chain",
        params={"underlying": "NIFTY", "expiry": "2026-01-15", "as_of": "2026-01-12"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["iv_source"] == "assumed" and data["data_source"] == "synthetic"
    assert "atm_strike" in data
    for row in data["rows"]:
        assert row["bid"] is None and row["ask"] is None and row["oi"] is None
