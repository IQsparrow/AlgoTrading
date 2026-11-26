"""Paper API names instruments (symbol, expiry, strike, CE or PE), not only their IDs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.paper import _instrument_out
from app.db.models import Instrument, Position
from tests.test_paper_api import PAPER, _account, _deploy, _dsl, _get, _insert, _market, _version

OPTION_SYMBOL = "NIFTY-OPT-2026-12-31-24000-CE"


def _option(db: Session) -> Instrument:
    row = Instrument(
        symbol=OPTION_SYMBOL,
        exchange="NFO",
        segment="OPT",
        name=OPTION_SYMBOL,
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 12, 31),
        strike=Decimal("24000.000000"),
        option_type="CE",
        lot_size=50,
        data_source="scrip_master",
        active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_deployments_and_orders_carry_the_instrument_parts(
    client: TestClient, auth_headers, instrument, db
):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    created = _deploy(client, auth_headers, account_id, version_id, instrument)
    assert created["instrument"]["symbol"] == instrument.symbol

    step = client.post(f"{PAPER}/deployments/{created['id']}/step", headers=auth_headers)
    assert step.status_code == 200, step.text

    deployments = _get(client, auth_headers, f"/accounts/{account_id}/deployments")
    assert deployments[0]["instrument"] == {
        "symbol": instrument.symbol,
        "segment": instrument.segment,
        "expiry": None,
        "strike": None,
        "option_type": None,
    }
    orders = _get(client, auth_headers, f"/accounts/{account_id}/orders")
    assert orders and all(o["instrument"]["symbol"] == instrument.symbol for o in orders)
    detail = _get(client, auth_headers, f"/orders/{orders[0]['id']}")
    assert detail["instrument"]["symbol"] == instrument.symbol


def test_an_open_option_position_shows_symbol_expiry_strike_and_right(
    client: TestClient, auth_headers, db
):
    option = _option(db)
    account_id = _account(client, auth_headers)
    db.add(
        Position(
            account_id=account_id,
            instrument_id=option.id,
            net_qty=50,
            avg_price=Decimal("105.11"),
            realized_pnl=Decimal("0"),
        )
    )
    db.commit()

    view = _get(client, auth_headers, f"/accounts/{account_id}")
    row = view["positions"][0]
    assert row["instrument_id"] == option.id  # the ID stays for callers that key on it
    assert row["instrument"] == {
        "symbol": OPTION_SYMBOL,
        "segment": "OPT",
        "expiry": "2026-12-31",
        "strike": "24000",  # no trailing zeros
        "option_type": "CE",
    }


def test_the_instrument_map_is_empty_for_no_ids_and_for_unknown_ids(db: Session):
    assert _instrument_out(db, set()) == {}
    assert _instrument_out(db, {"no-such-id"}) == {}
