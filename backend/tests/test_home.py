"""Home screen summary (UX-1b, docs/30 section 3.6): read only, curves from stored facts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.time import to_ist
from app.db.models import (
    Execution,
    Mt5Approval,
    Mt5Connection,
    Mt5Deal,
    Mt5Deployment,
    Order,
    User,
)
from app.home import service
from app.paper import service as paper_service
from tests.test_paper_api import _account, _deploy, _dsl, _insert, _market, _step, _version

D = Decimal
HOME = "/api/v1/home"


def _sum(values) -> Decimal:
    return sum((D(v) for v in values), D("0"))


# The route -----------------------------------------------------------------------------------


def test_needs_a_signed_in_user_and_a_known_market(client: TestClient, auth_headers):
    assert client.get(f"{HOME}?market=india").status_code == 401
    assert client.get(f"{HOME}?market=crypto", headers=auth_headers).status_code == 422
    assert client.get(f"{HOME}?market=india&days=1", headers=auth_headers).status_code == 422


def test_a_new_user_gets_empty_summaries_for_both_markets(client: TestClient, auth_headers):
    india = client.get(f"{HOME}?market=india", headers=auth_headers).json()
    assert india["tiles"] == {
        "equity": None,
        "closed_today": None,
        "open_positions": 0,
        "running": 0,
    }
    assert india["curve"]["points"] == [] and india["automation"] == []
    forex = client.get(f"{HOME}?market=forex", headers=auth_headers).json()
    assert forex["connection_id"] is None and forex["connected"] is False
    assert forex["curve"]["points"] == [] and forex["approvals_waiting"] == 0


# India ---------------------------------------------------------------------------------------


def test_india_curve_is_deposits_plus_closed_trades_and_ends_at_live_equity(
    client: TestClient, auth_headers, instrument, db: Session, user: User
):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    _step(client, auth_headers, dep["id"])
    orders_before = db.scalar(select(func.count()).select_from(Order))

    trades = paper_service.closed_trades(db, user, account_id, limit=10_000)["trades"]
    assert trades, "the sample market closes at least one trade"
    last_exit = max(t.exit_ts for t in trades)
    now = last_exit + timedelta(days=2)
    out = service.india(db, user, days=10, now=now)

    view = paper_service.account_view(db, user, account_id)
    assert out["tiles"]["equity"] == view["equity"]
    assert out["curve"]["points"][-1] == {
        "day": to_ist(now).date().isoformat(),
        "value": view["equity"],
    }
    # Every earlier day: capital plus the net of the trades closed by the end of that IST day.
    for point in out["curve"]["points"][:-1]:
        day_end = service._ist_day_end(datetime.fromisoformat(point["day"]).date())
        expected = D("100000") + _sum(t.net for t in trades if t.exit_ts < day_end)
        assert D(point["value"]) == expected, point
    assert out["tiles"]["closed_today"] == "0.00"  # nothing closed on `now`'s IST day
    assert out["automation"] == [
        {
            "id": dep["id"],
            "name": out["automation"][0]["name"],
            "symbol": "TESTSYM",
            "where": "Paper A",
            "mode": "paper",
            "status": "running",
            "has_position": out["automation"][0]["has_position"],
        }
    ]
    assert out["automation"][0]["name"].endswith("v1")
    assert out["tiles"]["running"] == 1
    # Read only: the summary placed no order and wrote no execution.
    assert db.scalar(select(func.count()).select_from(Order)) == orders_before
    assert db.scalar(select(func.count()).select_from(Execution)) > 0


def test_india_paused_deployment_is_listed_as_paused(
    client: TestClient, auth_headers, instrument, db, user
):
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    paper_service.set_deployment_enabled(db, user, dep["id"], False)
    db.commit()
    out = client.get(f"{HOME}?market=india", headers=auth_headers).json()
    assert [a["status"] for a in out["automation"]] == ["paused"]
    assert out["tiles"]["running"] == 0
    assert out["tiles"]["equity"] == "100000.00"


# Forex ---------------------------------------------------------------------------------------

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def _ms(days_ago: int, hour: int = 10) -> int:
    moment = (NOW - timedelta(days=days_ago)).replace(hour=hour, minute=0)
    return int(moment.timestamp() * 1000)


def _connection(db: Session, user: User, **over) -> Mt5Connection:
    row = Mt5Connection(
        user_id=user.id,
        label="Vantage demo",
        token_hash=f"h{db.scalar(select(func.count()).select_from(Mt5Connection))}",
        last_seen_at=NOW,
        account_json={
            "currency": "USD",
            "trade_mode": "demo",
            "balance": "1029.00",
            "equity": "1040.50",
        },
        positions_json=[{"symbol": "EURUSD.m", "profit": "12.00", "swap": "-0.50"}],
        day_start_date=NOW.date(),
        day_start_balance=D("1029.00"),
        **over,
    )
    db.add(row)
    db.commit()
    return row


def _deal(
    db: Session, conn: Mt5Connection, ticket: int, days_ago: int, profit: str, commission: str = "0"
) -> None:
    db.add(
        Mt5Deal(
            connection_id=conn.id,
            ticket=ticket,
            order_ticket=ticket,
            position_id=ticket,
            symbol="EURUSD.m",
            type="balance" if ticket == 1 else "sell",
            entry="out",
            volume=D("0.01"),
            price=D("1.1"),
            commission=D(commission),
            swap=D("0"),
            profit=D(profit),
            time_msc=_ms(days_ago),
        )
    )


def test_forex_curve_walks_back_from_the_reported_balance(db: Session, user: User):
    conn = _connection(db, user)
    _deal(db, conn, 1, 5, "1000.00")  # the deposit
    _deal(db, conn, 2, 2, "50.00")
    _deal(db, conn, 3, 1, "-20.00", commission="-1.00")
    db.commit()
    out = service.forex(db, user, days=10, now=NOW)

    points = {p["day"]: p["value"] for p in out["curve"]["points"]}
    day = lambda n: (NOW - timedelta(days=n)).date().isoformat()  # noqa: E731
    assert min(points) == day(5), "no line before the first stored deal"
    assert points[day(5)] == "1000.00"
    assert points[day(3)] == "1000.00"
    assert points[day(2)] == "1050.00"
    assert points[day(1)] == "1029.00"
    assert points[day(0)] == "1040.50"  # today: the reported equity
    assert out["tiles"] == {
        "balance": "1029.00",
        "equity": "1040.50",
        "today": "11.50",
        "open_positions": 1,
        "floating": "11.50",
        "running": 0,
    }
    assert out["currency"] == "USD" and out["is_demo"] is True and out["connected"] is True


def test_forex_lists_bots_and_counts_only_live_approvals(
    client: TestClient, auth_headers, db, user
):
    conn = _connection(db, user)
    bot = Mt5Deployment(
        connection_id=conn.id,
        strategy_version_id="missing",
        label="EMA cross",
        symbol="EURUSD.m",
        timeframe="M5",
        sizing_method="fixed_lots",
        sizing_value=D("0.01"),
        status="running",
    )
    db.add(bot)
    db.flush()
    for expires in (timedelta(seconds=30), timedelta(seconds=-5)):
        db.add(
            Mt5Approval(
                connection_id=conn.id,
                deployment_id=bot.id,
                decision_id="d",
                action="enter",
                plan_json={},
                created_at=NOW,
                expires_at=NOW + expires,
            )
        )
    db.commit()
    out = service.forex(db, user, now=NOW)
    assert out["approvals_waiting"] == 1  # the expired one does not count
    assert [(a["name"], a["symbol"], a["status"]) for a in out["automation"]] == [
        ("EMA cross", "EURUSD.m · M5", "running")
    ]
    assert out["tiles"]["running"] == 1


def test_forex_another_users_connection_is_not_found(client: TestClient, auth_headers, db):
    stranger = User(email="other@local", password_hash="x", role="member")
    db.add(stranger)
    db.commit()
    theirs = _connection(db, stranger)
    r = client.get(f"{HOME}?market=forex&connection_id={theirs.id}", headers=auth_headers)
    assert r.status_code == 404
