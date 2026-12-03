"""Real option premiums and market IV (D82), contract listing and the live index (docs/20 s4),
and the global kill switch (D79). Database tests use the in-memory SQLite fixture."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import IST
from app.db.models import Account, Instrument, RiskEvent, User
from app.fno.rates import dividend_yield, risk_free_rate, strike_step
from app.fno.real_contracts import REAL_LIVE_SOURCE, real_contract_symbol
from app.live.controls import global_kill_on, set_global_kill
from app.live.errors import LiveDataGap
from app.live.market import IV_SOURCE_MARKET, market_iv
from app.live.master import (
    is_listed_today,
    live_index_instrument,
    nse_venue,
    refresh_scrip_master,
    require_listed,
)
from app.live.premium import LiveOptionPricer
from app.options.pricer import expiry_instant, year_fraction
from app.options.pricing import bs_price
from app.options.selection import OptionContract, Selection
from app.paper.risk import RULE_GLOBAL_KILL

pytestmark = pytest.mark.usefixtures("live_spots")

FIXTURE = Path(__file__).parent / "fixtures" / "fno" / "scrip_master_sample.csv"
TODAY = date(2026, 11, 26)


def _ist(hour: int, minute: int) -> datetime:
    return IST.localize(datetime(2026, 11, 26, hour, minute)).astimezone(UTC)


def test_select_returns_the_scrip_master_symbol_of_the_chosen_strike():
    pricer = LiveOptionPricer(
        "NIFTY", premiums={}, selector=Selection("CE", "ATM", "CURRENT_WEEK")
    )
    contract = pricer.select(Decimal("24012"), TODAY)
    assert contract.symbol == real_contract_symbol(
        "NIFTY", "OPT", contract.expiry, contract.strike, "CE"
    )
    assert contract.strike % strike_step("NIFTY") == 0


def test_premium_is_the_stored_real_bar_and_a_missing_bar_is_a_gap_not_an_estimate():
    contract = OptionContract(
        underlying="NIFTY",
        right="CE",
        strike=Decimal("24000"),
        expiry=date(2026, 12, 31),
        symbol="NIFTY-OPT-2026-12-31-24000-CE",
    )
    at = _ist(9, 20)
    premium = (Decimal("150"), Decimal("152"), Decimal("149"), Decimal("151"))
    pricer = LiveOptionPricer(
        "NIFTY", premiums={(contract.symbol, at): premium}, pinned=contract
    )
    und = Decimal("24010")
    assert pricer.ohlc(und, und, und, und, at, contract) == premium
    assert pricer.premium(und, at, contract) == Decimal("151")
    with pytest.raises(LiveDataGap) as gap:
        pricer.ohlc(und, und, und, und, at + timedelta(minutes=5), contract)
    assert gap.value.symbol == contract.symbol


def test_after_expiry_the_premium_is_intrinsic_at_the_index_close():
    contract = OptionContract(
        underlying="NIFTY",
        right="CE",
        strike=Decimal("24000"),
        expiry=date(2026, 11, 26),
        symbol="NIFTY-OPT-2026-11-26-24000-CE",
    )
    pricer = LiveOptionPricer("NIFTY", premiums={}, pinned=contract)
    after = expiry_instant(date(2026, 11, 26)) + timedelta(minutes=1)
    spot = Decimal("24050")
    assert pricer.ohlc(spot, spot, spot, spot, after, contract) == (
        Decimal("50"),
        Decimal("50"),
        Decimal("50"),
        Decimal("50"),
    )


def test_market_iv_recovers_the_volatility_that_priced_the_premium():
    spot = Decimal("24000")
    strike = Decimal("24000")
    expiry = date(2026, 12, 31)
    at = _ist(9, 20)
    rate, dividend = risk_free_rate(), dividend_yield("NIFTY")
    price = bs_price(spot, strike, year_fraction(at, expiry), rate, dividend, Decimal("0.2"), "CE")
    iv = market_iv(Decimal(str(price)), spot, strike, expiry, at, "CE", rate, dividend)
    assert iv is not None
    assert abs(iv - Decimal("0.2")) < Decimal("0.0005")
    assert IV_SOURCE_MARKET == "market"


def test_market_iv_is_none_when_the_premium_is_outside_the_model():
    rate, dividend = risk_free_rate(), dividend_yield("NIFTY")
    result = market_iv(
        Decimal("1"),
        Decimal("24000"),
        Decimal("23000"),
        date(2026, 12, 31),
        _ist(9, 20),
        "CE",
        rate,
        dividend,
    )
    assert result is None


def test_live_index_is_created_once_with_the_token_of_its_spot_instrument(db: Session):
    first = live_index_instrument(db, "NIFTY")
    second = live_index_instrument(db, "NIFTY")
    assert first.id == second.id
    assert first.instrument_token == "26000"  # from the spot instrument, not a built-in table
    assert first.data_source == REAL_LIVE_SOURCE
    with pytest.raises(ValidationError):
        live_index_instrument(db, "SENSEX")


def test_derivatives_map_to_nfo_and_the_index_to_nse(db: Session):
    fut = Instrument(
        symbol="X", exchange="NSE", segment="FUT", name="x", data_source="scrip_master"
    )
    index = Instrument(symbol="NIFTY-LIVE", exchange="NSE", segment="IDX", name="i")
    assert nse_venue(fut) == "NFO"
    assert nse_venue(index) == "NSE"


def test_only_todays_scrip_master_contracts_are_listed(db: Session):
    listed = Instrument(
        symbol="L",
        exchange="NSE",
        segment="FUT",
        name="l",
        expiry_date=date(2026, 12, 31),
        data_source="scrip_master",
        active=True,
    )
    expired = Instrument(
        symbol="E",
        exchange="NSE",
        segment="FUT",
        name="e",
        expiry_date=date(2026, 11, 25),
        data_source="scrip_master",
        active=True,
    )
    synthetic = Instrument(
        symbol="S",
        exchange="NSE",
        segment="FUT",
        name="s",
        expiry_date=date(2026, 12, 31),
        data_source="synthetic",
        active=True,
    )
    assert is_listed_today(listed, TODAY)
    assert not is_listed_today(expired, TODAY)
    assert not is_listed_today(synthetic, TODAY)
    with pytest.raises(ValidationError):
        require_listed(expired, TODAY)


def test_refreshing_the_master_imports_the_contracts_and_commits(db: Session):
    report = refresh_scrip_master(db, FIXTURE.read_text(encoding="utf-8"), TODAY)
    assert report.contracts_created == 3
    row = db.scalar(select(Instrument).where(Instrument.symbol == "NIFTY-FUT-2026-11-26"))
    assert row is not None
    assert row.data_source == "scrip_master"
    assert row.instrument_token == "35001"


def test_global_kill_switch_is_one_switch_with_one_event_per_paper_account(db: Session):
    user = User(email="kill@local", password_hash="not-used")
    db.add(user)
    db.commit()
    db.add(
        Account(
            user_id=user.id,
            name="A",
            market="IN",
            mode="paper",
            base_currency="INR",
            capital_allocation=Decimal("1000"),
            enabled=True,
        )
    )
    db.commit()
    now = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
    assert global_kill_on(db) is False
    set_global_kill(db, user, True, now)
    assert global_kill_on(db) is True
    events = db.scalars(select(RiskEvent).where(RiskEvent.rule == RULE_GLOBAL_KILL)).all()
    assert len(events) == 1
    set_global_kill(db, user, False, now)
    assert global_kill_on(db) is False
