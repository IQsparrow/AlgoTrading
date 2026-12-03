"""Option guards: no ATR/points on premiums, cost-model mismatch refused, alias map, expiry time."""

from __future__ import annotations

import copy
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.backtest.simulator import SimConfig, simulate
from app.db.models import Instrument
from app.fno.costs import fno_cost_model
from app.fno.margin import margin_model_from_config
from app.fno.underlyings import resolve_underlying
from app.options.chain import build_chain
from app.options.pricer import OptionPricer, expiry_instant, session_open, settlement
from app.options.selection import Selection
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.validator import validate_dsl

API = "/api/v1"
STRATEGIES = f"{API}/strategies"
BACKTESTS = f"{API}/backtests"


def _close_above(const: str) -> dict:
    condition = {"type": "compare", "left": "close", "op": ">", "right": {"const": const}}
    return {"type": "group", "op": "AND", "conditions": [condition]}


def _option_dsl(**risk_overrides) -> dict:
    risk = {
        "position_sizing": {"method": "fixed_qty", "value": "50"},
        "stop_loss": {"method": "percent", "value": "90"},
    }
    risk.update(risk_overrides)
    return {
        "dsl_schema_version": "1.2",
        "meta": {"name": "atm"},
        "context": {"timeframe": "15m"},
        "indicators": [],
        "entry": _close_above("0"),
        "exit": _close_above("1000000"),
        "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
        "risk": risk,
    }


def _bar(day: date, minute: int, close: Decimal) -> Bar:
    return Bar(
        ts=datetime(day.year, day.month, day.day, 3, 45, tzinfo=UTC) + timedelta(minutes=minute),
        open=close - 10,
        high=close + 20,
        low=close - 20,
        close=close,
        volume=Decimal(1),
    )


def test_option_strategy_refuses_atr_and_points_distances():
    dsl = _option_dsl(
        stop_loss={"method": "atr", "value": "2"},
        target={"method": "points", "value": "50"},
        trailing_stop={"enabled": True, "method": "atr", "value": "1"},
    )
    paths = {e.path for e in validate_dsl(dsl).errors}
    assert {"risk.stop_loss.method", "risk.target.method", "risk.trailing_stop.method"} <= paths


def test_option_strategy_accepts_percent_stop_and_rr_target():
    dsl = _option_dsl(
        stop_loss={"method": "percent", "value": "25"},
        target={"method": "rr", "value": "2"},
    )
    result = validate_dsl(dsl)
    assert result.errors == []


def test_option_refuses_the_equity_cost_model(client: TestClient, auth_headers, db: Session):
    db.add(Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50"))
    db.commit()
    nifty = db.query(Instrument).filter_by(symbol="NIFTY 50").one()
    sid = client.post(STRATEGIES, json={"name": "opt"}, headers=auth_headers).json()["id"]
    dsl_json = copy.deepcopy(_option_dsl())
    version = client.post(
        f"{STRATEGIES}/{sid}/versions", json={"dsl_json": dsl_json}, headers=auth_headers
    ).json()["id"]
    body = {
        "strategy_version_id": version,
        "instrument_id": nifty.id,
        "from_ts": "2026-11-20T00:00:00+05:30",
        "to_ts": "2026-11-26T23:59:59+05:30",
        "initial_capital": "100000",
        "slippage_bps": "5",
        "cost_model": "in_equity_intraday_v1",
    }
    r = client.post(BACKTESTS, json=body, headers=auth_headers)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["details"]["required"] == "in_fno_v1"


def test_alias_resolves_nifty_50_to_the_nifty_underlying(db):
    assert resolve_underlying(db, "NIFTY 50") == "NIFTY"
    assert resolve_underlying(db, "  nifty bank ") == "BANKNIFTY"
    assert resolve_underlying(db, "UNKNOWN") is None


def test_nifty_50_chain_matches_the_nifty_chain(client: TestClient, auth_headers):
    query = {"expiry": "2026-01-15", "as_of": "2026-01-12"}
    url = f"{API}/fno/chain"
    alias = client.get(url, params={"underlying": "NIFTY 50", **query}, headers=auth_headers)
    plain = client.get(url, params={"underlying": "NIFTY", **query}, headers=auth_headers)
    assert alias.status_code == plain.status_code == 200, alias.text
    assert alias.json()["spot"] == plain.json()["spot"]
    assert alias.json()["rows"] == plain.json()["rows"]


def test_atm_chain_on_expiry_morning_keeps_time_value():
    expiry = date(2026, 1, 15)
    rows = build_chain("NIFTY", expiry, expiry, Decimal("24100"), wings=0)
    assert rows
    for row in rows:
        assert row.time_years > 0
        assert row.premium >= 0
    atm_ce = next(row for row in rows if row.right == "CE")
    assert atm_ce.premium > 0
    assert build_chain("NIFTY", expiry, date(2026, 1, 16), Decimal("24100"), wings=0) == []


def test_atm_premium_at_0915_on_expiry_is_above_intrinsic():
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    spot = Decimal("24100")
    contract = pricer.select(spot, date(2026, 1, 14))
    assert contract.expiry == date(2026, 1, 15)
    intrinsic = settlement("CE", contract.strike, spot)
    assert pricer.premium(spot, session_open(contract.expiry), contract) > intrinsic


def test_settlement_is_intrinsic_from_1530_ist_on_expiry():
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    contract = pricer.select(Decimal("24100"), date(2026, 1, 14))
    expiry = contract.expiry
    atm = Decimal("24100")
    assert pricer.premium(atm, expiry_instant(expiry) - timedelta(minutes=1), contract) > 0
    itm = Decimal("24200")
    intrinsic = settlement("CE", contract.strike, itm)
    assert pricer.premium(itm, expiry_instant(expiry), contract) == intrinsic
    later = expiry_instant(expiry) + timedelta(minutes=15)
    assert pricer.premium(itm, later, contract) == intrinsic
    next_open = session_open(date(2026, 1, 16))
    assert pricer.premium(itm, next_open, contract) == intrinsic


def test_pricer_is_settlement_on_and_after_expiry_and_positive_before():
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    contract = pricer.select(Decimal("24100"), date(2026, 1, 14))
    assert contract.expiry == date(2026, 1, 15)
    assert pricer.premium(Decimal("24100"), session_open(date(2026, 1, 14)), contract) > 0
    for bar_date in (date(2026, 1, 15), date(2026, 1, 16)):
        spot = Decimal("24200")
        at = expiry_instant(bar_date) + timedelta(hours=1)
        assert pricer.premium(spot, at, contract) == settlement("CE", contract.strike, spot)


def test_later_bars_do_not_change_the_entry_strike_price_or_quantity():
    monday = date(2026, 1, 12)
    bars = [
        _bar(monday, 0, Decimal("24000")),
        _bar(monday, 15, Decimal("24110")),
        _bar(date(2026, 1, 15), 0, Decimal("24300")),
        _bar(date(2026, 1, 15), 15, Decimal("24320")),
    ]
    moved_close = Decimal("30000")
    changed = bars[:2] + [
        replace(
            bar,
            open=moved_close - 10,
            high=moved_close + 20,
            low=moved_close - 20,
            close=moved_close,
        )
        for bar in bars[2:]
    ]
    dsl = StrategyDSL.model_validate(_option_dsl())
    config = SimConfig(
        initial_capital=Decimal("1000000"),
        slippage_bps=Decimal(0),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("OPT"),
        segment="OPT",
        product="NRML",
        underlying="NIFTY",
        no_entry_days_before_expiry=0,
        margin_model=margin_model_from_config(),
        option_pricer=OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK")),
    )
    base = simulate(dsl, bars, config).trades
    moved = simulate(dsl, changed, config).trades
    assert base and moved
    assert moved[0].entry_ts == base[0].entry_ts
    assert moved[0].entry_price == base[0].entry_price
    assert moved[0].qty == base[0].qty
    assert moved[0].exit_price != base[0].exit_price, "non-vacuity: later bars must change the exit"
