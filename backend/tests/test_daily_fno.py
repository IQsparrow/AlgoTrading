"""Daily F&O positional backtests (D71). Equity and options on daily bars stay refused."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.backtest.service as backtest_service
from app.backtest.costs import IN_EQUITY_INTRADAY_V1
from app.backtest.simulator import SimConfig, simulate
from app.core.errors import ValidationError
from app.core.time import to_ist
from app.db.models import Instrument, User
from app.fno.catalog import upsert_synthetic_contracts
from app.fno.costs import fno_cost_model
from app.paper.service import create_account, create_deployment, step_deployment
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

API = "/api/v1"
FIXED_NOW = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
FIRST = datetime(2026, 11, 16, 18, 30, tzinfo=UTC)  # 00:00 IST, 17 Nov 2026
ALWAYS = {"type": "group", "op": "AND", "conditions": [
    {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}]}
NEVER = {"type": "group", "op": "AND", "conditions": [
    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}]}
EXIT_ABOVE_103_5 = {"type": "group", "op": "AND", "conditions": [
    {"type": "compare", "left": "close", "op": ">", "right": {"const": "103.5"}}]}


def _dsl_dict(exit_: dict = NEVER, timeframe: str = "1d") -> dict:
    return {
        "dsl_schema_version": "1.2",
        "meta": {"name": "daily"},
        "context": {"timeframe": timeframe},
        "indicators": [],
        "entry": ALWAYS,
        "exit": exit_,
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "50"},
            "stop_loss": {"method": "percent", "value": "90"},
        },
    }


def _dsl(exit_: dict = NEVER, timeframe: str = "1d") -> StrategyDSL:
    return StrategyDSL.model_validate(_dsl_dict(exit_, timeframe))


def _daily(closes: list[int]) -> list[Bar]:
    bars: list[Bar] = []
    previous = Decimal(closes[0])
    for i, value in enumerate(closes):
        close = Decimal(value)
        opened = previous
        bars.append(
            Bar(
                ts=FIRST + timedelta(days=i),
                open=opened,
                high=max(opened, close),
                low=min(opened, close),
                close=close,
                volume=Decimal("1"),
            )
        )
        previous = close
    return bars


def _cfg(expiry: date | None = date(2027, 1, 28)) -> SimConfig:
    return SimConfig(
        initial_capital=Decimal("1000000"),
        slippage_bps=Decimal("0"),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        underlying="NIFTY",
        expiry_date=expiry,
        daily_bars=True,
    )


def test_a_daily_entry_fills_at_the_next_open_and_the_position_is_held_across_days():
    bars = _daily([100, 101, 102, 104, 103, 101, 99])
    result = simulate(_dsl(exit_=EXIT_ABOVE_103_5), bars, _cfg())
    trade = result.trades[0]
    assert trade.entry_ts == bars[1].ts and trade.entry_price == Decimal("100")
    # The exit rule fires on day 3 and fills at day 4's open. No MIS square-off intervenes.
    assert trade.exit_ts == bars[4].ts and trade.exit_price == Decimal("104")
    assert trade.exit_reason == "exit rules satisfied"


def test_a_daily_position_still_open_at_expiry_exits_at_the_expiry_day_close():
    closes = [100, 101, 102, 103, 104, 105]
    bars = _daily(closes)
    expiry = to_ist(bars[3].ts).date()  # IST session date of bar 3
    result = simulate(_dsl(), bars, _cfg(expiry=expiry))
    trade = result.trades[0]
    assert trade.exit_reason == "EXPIRY"
    assert trade.exit_ts == bars[3].ts and trade.exit_price == Decimal("103")


def test_intraday_equity_is_not_affected_by_the_daily_flag():
    bars = _daily([100, 101, 102])
    cfg = SimConfig(
        initial_capital=Decimal("100000"),
        slippage_bps=Decimal("0"),
        lot_size=1,
        tick_size=Decimal("0.05"),
        cost_model=IN_EQUITY_INTRADAY_V1,
        segment="EQ",
        product="MIS",
    )
    result = simulate(_dsl(), bars, cfg)
    # Single-bar sessions take no decisions when the daily flag is off, so equity opens nothing.
    assert result.trades == []


API_SETUP = date(2026, 11, 16)


@pytest.fixture
def nifty(db: Session, monkeypatch) -> Instrument:
    monkeypatch.setattr(backtest_service, "now_utc", lambda: FIXED_NOW)
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50")
    db.add(index)
    db.commit()
    upsert_synthetic_contracts(db, as_of=API_SETUP)
    db.commit()
    return index


def _version(client: TestClient, headers: dict, timeframe: str) -> str:
    strategy = client.post(
        f"{API}/strategies", json={"name": f"daily-{timeframe}"}, headers=headers
    )
    version = client.post(
        f"{API}/strategies/{strategy.json()['id']}/versions",
        json={"dsl_json": _dsl_dict(timeframe=timeframe)},
        headers=headers,
    )
    assert version.status_code == 200, version.text
    return version.json()["id"]


def test_daily_nifty_futures_continuous_backtest_runs_with_rollovers(
    client: TestClient, auth_headers: dict, nifty: Instrument
):
    body = {
        "strategy_version_id": _version(client, auth_headers, "1d"),
        "instrument_id": nifty.id,
        "from_ts": "2026-11-16T00:00:00+05:30",
        "to_ts": "2026-11-25T23:59:59+05:30",
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
        "contract_mode": "continuous",
    }
    response = client.post(f"{API}/backtests", json=body, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "SUCCEEDED"
    trades = client.get(
        f"{API}/backtests/{response.json()['id']}/trades", headers=auth_headers
    ).json()
    assert any(t["exit_reason"] == "ROLLOVER" for t in trades)


def _real_contract_without_bars(db: Session) -> None:
    # A real contract (imported contract file) replaces the synthetic series, but has no bars.
    db.add(
        Instrument(
            symbol="NIFTY-FUT-2026-12-29",
            exchange="NFO",
            segment="FUT",
            name="NIFTY-FUT-2026-12-29",
            lot_size=65,
            tick_size=Decimal("0.05"),
            underlying_symbol="NIFTY",
            expiry_date=date(2026, 12, 29),
            data_source="scrip_master",
            active=True,
        )
    )
    db.commit()


def test_continuous_run_on_real_contracts_without_real_bars_is_refused_not_a_500(
    client: TestClient, auth_headers: dict, db: Session, nifty: Instrument
):
    _real_contract_without_bars(db)
    body = {
        "strategy_version_id": _version(client, auth_headers, "15m"),
        "instrument_id": nifty.id,
        "from_ts": "2026-11-16T00:00:00+05:30",
        "to_ts": "2026-11-25T23:59:59+05:30",
        "initial_capital": "5000000",
        "slippage_bps": "5",
        "cost_model": "in_fno_v1",
        "contract_mode": "continuous",
    }
    response = client.post(f"{API}/backtests", json=body, headers=auth_headers)
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "BACKTEST_REFUSED"
    assert "no real bars at 15m" in error["message"]


def test_paper_step_on_real_contracts_without_real_bars_is_a_validation_error(
    client: TestClient, auth_headers: dict, db: Session, nifty: Instrument, user: User
):
    _real_contract_without_bars(db)
    account = create_account(db, user, name="Roll", capital=Decimal("5000000"))
    deployment = create_deployment(
        db,
        user,
        account_id=account.id,
        strategy_version_id=_version(client, auth_headers, "15m"),
        instrument_id=nifty.id,
        from_ts=datetime(2026, 11, 16, tzinfo=UTC),
        slippage_bps=Decimal("5"),
        contract_mode="continuous",
    )
    with pytest.raises(ValidationError, match="no real bars at 15m"):
        step_deployment(db, user, deployment.id)


def test_daily_equity_backtests_are_still_refused(
    client: TestClient, auth_headers: dict, db: Session, nifty: Instrument
):
    reliance = Instrument(symbol="RELIANCE", exchange="NSE", segment="EQ", name="Reliance")
    db.add(reliance)
    db.commit()
    body = {
        "strategy_version_id": _version(client, auth_headers, "1d"),
        "instrument_id": reliance.id,
        "from_ts": "2026-11-16T00:00:00+05:30",
        "to_ts": "2026-11-25T23:59:59+05:30",
        "initial_capital": "100000",
        "slippage_bps": "5",
        "cost_model": "in_equity_intraday_v1",
        "contract_mode": "specific",
    }
    response = client.post(f"{API}/backtests", json=body, headers=auth_headers)
    assert response.status_code == 422, response.text
    assert "positional" in response.text
