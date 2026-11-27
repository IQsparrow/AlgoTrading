"""Market session status and the owner's holiday calendar (D102)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from app.core import sessions
from app.core.security import create_access_token
from app.db.models import Account, PaperDeployment, User

API = "/api/v1"
FRIDAY_NOON = datetime(2026, 11, 27, 6, 30, tzinfo=UTC)  # Fri 12:00 IST
FRIDAY_EVENING = datetime(2026, 11, 27, 13, 0, tzinfo=UTC)  # Fri 18:30 IST
SATURDAY = datetime(2026, 11, 28, 6, 30, tzinfo=UTC)
MONDAY = date(2026, 11, 30)


@pytest.fixture(autouse=True)
def empty_calendar():
    sessions.load_holidays(set())
    yield
    sessions.load_holidays(set())


def test_open_during_the_session_with_a_closing_time():
    status = sessions.market_status(FRIDAY_NOON)
    assert status["open"] is True and status["trading_day"] is True
    assert status["closes_at"] == "2026-11-27T10:00:00+00:00"  # 15:30 IST
    assert status["next_open_at"] == "2026-11-30T03:45:00+00:00"  # Monday 09:15 IST
    assert (status["session_open"], status["session_close"]) == ("09:15", "15:30")
    assert status["holidays_loaded"] is False and status["holiday"] is None


def test_closed_after_hours_and_at_the_weekend_points_at_the_next_open():
    evening = sessions.market_status(FRIDAY_EVENING)
    assert evening["open"] is False and evening["closes_at"] is None
    assert evening["next_open_at"] == "2026-11-30T03:45:00+00:00"
    weekend = sessions.market_status(SATURDAY)
    assert weekend["open"] is False and weekend["trading_day"] is False
    assert weekend["next_open_at"] == "2026-11-30T03:45:00+00:00"


def test_before_the_open_the_next_open_is_today():
    early = datetime(2026, 11, 27, 2, 0, tzinfo=UTC)  # Fri 07:30 IST
    assert sessions.market_status(early)["next_open_at"] == "2026-11-27T03:45:00+00:00"


def test_a_holiday_closes_the_market_and_moves_the_next_open():
    sessions.load_holidays({MONDAY: "Test holiday", date(2026, 11, 27): ""})
    friday = sessions.market_status(FRIDAY_NOON)
    assert friday["open"] is False and friday["holiday"] == "Exchange holiday"
    assert friday["holidays_loaded"] is True
    assert friday["next_open_at"] == "2026-12-01T03:45:00+00:00"  # Tuesday: Monday is a holiday
    assert sessions.is_trading_day(MONDAY) is False


def test_a_plain_set_of_dates_is_still_accepted():
    sessions.load_holidays({MONDAY})
    assert sessions.holiday_name(MONDAY) == "" and sessions.holiday_name(date(2026, 12, 1)) is None


def test_status_route_and_the_live_paper_flag(client, auth_headers, db, user, instrument):
    body = client.get(f"{API}/market/status", headers=auth_headers).json()
    assert body["exchange"] == "NSE" and body["live_paper_active"] is False
    assert {"open", "next_open_at", "holidays_loaded", "now_ist"} <= set(body)
    assert client.get(f"{API}/market/status").status_code == 401

    account = Account(user_id=user.id, name="A", mode="paper")
    db.add(account)
    db.flush()
    dep = PaperDeployment(
        account_id=account.id,
        strategy_version_id="v",
        instrument_id=instrument.id,
        mode="paper-live",
        timeframe="5m",
        from_ts=FRIDAY_NOON,
        slippage_bps=0,
        cost_model_id="in_fno_v1",
        enabled=True,
        engine_state_json={},
    )
    db.add(dep)
    db.commit()
    assert client.get(f"{API}/market/status", headers=auth_headers).json()["live_paper_active"]

    other = User(email="other@local", password_hash="x")
    db.add(other)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    assert client.get(f"{API}/market/status", headers=headers).json()["live_paper_active"] is False

    dep.enabled = False
    db.commit()
    paused = client.get(f"{API}/market/status", headers=auth_headers).json()
    assert paused["live_paper_active"] is False


def test_the_owner_replaces_the_calendar_and_it_takes_effect(client, auth_headers, db):
    assert client.get(f"{API}/market/holidays", headers=auth_headers).json() == {
        "holidays": [],
        "holidays_loaded": False,
    }
    put = client.put(
        f"{API}/market/holidays",
        json={"holidays": [{"day": "2026-11-30", "name": "Test holiday"}, {"day": "2026-12-25"}]},
        headers=auth_headers,
    )
    assert put.status_code == 200
    assert put.json()["holidays"] == [
        {"day": "2026-11-30", "name": "Test holiday"},
        {"day": "2026-12-25", "name": ""},
    ]
    assert sessions.is_trading_day(MONDAY) is False and sessions.holidays_loaded() is True

    replaced = client.put(f"{API}/market/holidays", json={"holidays": []}, headers=auth_headers)
    assert replaced.json()["holidays_loaded"] is False
    assert sessions.is_trading_day(MONDAY) is True


def test_calendar_validation_and_owner_only(client, auth_headers, db):
    def put(holidays, headers=auth_headers):
        return client.put(f"{API}/market/holidays", json={"holidays": holidays}, headers=headers)

    assert put([{"day": "2026-11-28"}]).status_code == 422  # a Saturday
    assert put([{"day": "2026-11-30"}, {"day": "2026-11-30"}]).status_code == 422
    assert put([{"day": "not-a-date"}]).status_code == 422
    assert put([{"day": "2026-11-30", "extra": 1}]).status_code == 422
    member = User(email="member@local", password_hash="x")
    db.add(member)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    assert put([{"day": "2026-11-30"}], headers).status_code == 403
    assert client.get(f"{API}/market/holidays", headers=headers).status_code == 200
