"""Daily summary (docs/20): trades, P&L, costs, drawdown, risk events, data gaps, and the send."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.service import DAILY_SUMMARY, AlertService, set_alerts
from app.core.config import get_settings
from app.core.time import IST
from app.db.models import Execution, PaperDeployment, Position, RiskEvent, SystemControl
from app.live.runner import SUMMARY_KEY
from app.paper.summary import closed_trades, max_drawdown, summary_text
from tests.test_alerts import FakeChannel, settle
from tests.test_live_subscriptions import _runner
from tests.test_paper_api import (
    PAPER,
    _account,
    _deploy,
    _dsl,
    _get,
    _insert,
    _market,
    _step,
    _version,
)

D = Decimal
T0 = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)


def ex(
    seq: int, side: str, qty: int, price: str, fee: str, minute: int, inst: str = "i1"
) -> Execution:
    return Execution(
        seq=seq,
        order_id="o",
        account_id="a",
        instrument_id=inst,
        side=side,
        qty=qty,
        price=D(price),
        fee=D(fee),
        ts_utc=T0 + timedelta(minutes=minute),
    )


# Pairing fills into closed trades --------------------------------------------------------------


def test_a_long_round_trip_has_gross_costs_and_net():
    trades = closed_trades([ex(1, "BUY", 10, "100", "2", 0), ex(2, "SELL", 10, "110", "3", 5)])
    assert len(trades) == 1
    assert (trades[0].gross, trades[0].costs, trades[0].net) == (D("100"), D("5"), D("95"))


def test_a_short_round_trip_gains_when_the_price_falls():
    trades = closed_trades([ex(1, "SELL", 10, "100", "2", 0), ex(2, "BUY", 10, "90", "3", 5)])
    assert (trades[0].gross, trades[0].net) == (D("100"), D("95"))


def test_a_losing_trade_has_negative_net():
    trades = closed_trades([ex(1, "BUY", 10, "100", "1", 0), ex(2, "SELL", 10, "99", "1", 5)])
    assert trades[0].net == D("-12")


def test_scaling_in_uses_the_average_price():
    fills = [
        ex(1, "BUY", 10, "100", "1", 0),
        ex(2, "BUY", 10, "110", "1", 1),
        ex(3, "SELL", 20, "120", "2", 2),
    ]
    trades = closed_trades(fills)
    assert len(trades) == 1 and trades[0].gross == D("300")  # (120 - 105) x 20
    assert trades[0].costs == D("4")


def test_a_partial_close_keeps_the_rest_open_with_its_share_of_the_fee():
    fills = [
        ex(1, "BUY", 10, "100", "4", 0),
        ex(2, "SELL", 4, "110", "2", 1),
        ex(3, "SELL", 6, "120", "3", 2),
    ]
    first, second = closed_trades(fills)
    assert (first.gross, first.costs) == (D("40"), D("1.6") + D("2"))
    assert (second.gross, second.costs) == (D("120"), D("2.4") + D("3"))
    assert first.costs + second.costs == D("4") + D("2") + D("3")  # every fee is counted once


def test_a_fill_that_flips_the_position_closes_it_and_opens_the_other_way():
    fills = [
        ex(1, "BUY", 10, "100", "1", 0),
        ex(2, "SELL", 15, "110", "3", 1),
        ex(3, "BUY", 5, "100", "1", 2),
    ]
    first, second = closed_trades(fills)
    assert first.gross == D("100") and second.gross == D("50")  # the short of 5 from 110 to 100


def test_instruments_do_not_mix():
    fills = [
        ex(1, "BUY", 1, "100", "0", 0, "a"),
        ex(2, "BUY", 1, "50", "0", 1, "b"),
        ex(3, "SELL", 1, "60", "0", 2, "b"),
        ex(4, "SELL", 1, "90", "0", 3, "a"),
    ]
    by_instrument = {t.instrument_id: t.gross for t in closed_trades(fills)}
    assert by_instrument == {"b": D("10"), "a": D("-10")}


def test_open_fills_alone_make_no_trade():
    assert closed_trades([ex(1, "BUY", 10, "100", "1", 0)]) == []


# Drawdown ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pnls, expected",
    [
        ([], "0"),
        (["10", "20"], "0"),  # only gains
        (["10", "-30", "5"], "30"),  # peak 10 to trough -20 is 30
        (["-10", "-5"], "15"),  # a fall from the starting zero counts
        (["50", "-20", "-10", "40", "-5"], "30"),
    ],
)
def test_max_drawdown_is_the_largest_fall_from_a_running_peak(pnls: list[str], expected: str):
    assert max_drawdown([D(p) for p in pnls]) == D(expected)


# Against the engine's books ---------------------------------------------------------------------


def test_each_day_matches_the_engine_realized_by_day_and_the_position_total(
    client: TestClient, auth_headers, instrument, db: Session
):
    _insert(db, instrument, _market(days=3, seed=11))
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    _step(client, auth_headers, dep["id"])

    state = db.get(PaperDeployment, dep["id"]).engine_state_json
    engine_by_day = {day: D(value) for day, value in state["realized_by_day"].items()}
    assert engine_by_day, "the market must close at least one trade"

    summed = D("0")
    for day, expected in engine_by_day.items():
        body = _get(client, auth_headers, f"/summary?day={day}&mode=paper")
        account = body["accounts"][0]
        assert D(account["realized_pnl"]) == expected.quantize(D("0.01"))
        assert D(account["gross_pnl"]) - D(account["costs"]) == D(account["realized_pnl"])
        assert account["wins"] + account["losses"] <= account["trades"]
        assert account["unrealized_pnl"] is None  # a past day has no mark
        summed += D(account["realized_pnl"])
    position = db.scalar(select(Position).where(Position.account_id == account_id))
    assert summed == position.realized_pnl.quantize(D("0.01"))


# API -----------------------------------------------------------------------------------------


def test_the_summary_rejects_an_unknown_mode(client: TestClient, auth_headers):
    r = client.get(f"{PAPER}/summary?mode=live", headers=auth_headers)
    assert r.status_code == 422 and "mode must be" in r.json()["error"]["message"]


def test_the_summary_needs_a_login(client: TestClient):
    assert client.get(f"{PAPER}/summary").status_code == 401


def test_the_default_mode_is_paper_live_so_a_paper_only_account_is_left_out(
    client: TestClient, auth_headers, instrument, db: Session
):
    _insert(db, instrument, _market())
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    _deploy(client, auth_headers, account_id, version_id, instrument)  # mode paper

    assert _get(client, auth_headers, "/summary?day=2026-01-05")["accounts"] == []
    assert len(_get(client, auth_headers, "/summary?day=2026-01-05&mode=paper")["accounts"]) == 1
    assert len(_get(client, auth_headers, "/summary?day=2026-01-05&mode=all")["accounts"]) == 1


def test_today_shows_unrealized_and_defaults_to_the_ist_day(client: TestClient, auth_headers):
    _account(client, auth_headers)
    body = _get(client, auth_headers, "/summary?mode=all")
    today = datetime.now(IST).date().isoformat()
    assert body["day"] == today
    account = body["accounts"][0]
    assert account["unrealized_pnl"] == "0.00" and account["trades"] == 0


def test_risk_events_are_counted_by_rule_and_data_gaps_are_listed_with_their_text(
    client: TestClient, auth_headers, db: Session
):
    account_id = _account(client, auth_headers)
    day = datetime(2026, 1, 5, 6, 0, tzinfo=UTC)

    def add(rule: str, decision: str, reason: str, minute: int) -> None:
        db.add(
            RiskEvent(
                account_id=account_id,
                deployment_id=None,
                order_id=None,
                rule=rule,
                decision=decision,
                reason=reason,
                ts_utc=day + timedelta(minutes=minute),
            )
        )

    add("FEED_HALT", "HALT", "feed stale", 0)
    add("FEED_HALT", "HALT", "feed stale", 1)
    add("KILL_SWITCH", "INFO", "kill switch on", 2)
    add("DATA_GAP", "INFO", "live data gap: 5 session minute(s) missing, 11:25-11:30 IST", 3)
    add("FEED_HALT", "HALT", "other day", 24 * 60)  # the next day is not counted
    db.commit()

    account = _get(client, auth_headers, "/summary?day=2026-01-05&mode=all")["accounts"][0]
    assert account["risk_events"] == [
        {"rule": "FEED_HALT", "decision": "HALT", "count": 2},
        {"rule": "KILL_SWITCH", "decision": "INFO", "count": 1},
    ]
    assert [g["reason"] for g in account["data_gaps"]] == [
        "live data gap: 5 session minute(s) missing, 11:25-11:30 IST"
    ]


def test_the_day_is_the_ist_day_not_the_utc_day(client: TestClient, auth_headers, db: Session):
    account_id = _account(client, auth_headers)
    # 20:00 UTC on 5 Jan is 01:30 IST on 6 Jan.
    db.add(
        RiskEvent(
            account_id=account_id,
            deployment_id=None,
            order_id=None,
            rule="FEED_HALT",
            decision="HALT",
            reason="late",
            ts_utc=datetime(2026, 1, 5, 20, 0, tzinfo=UTC),
        )
    )
    db.commit()
    jan5 = _get(client, auth_headers, "/summary?day=2026-01-05&mode=all")["accounts"][0]
    jan6 = _get(client, auth_headers, "/summary?day=2026-01-06&mode=all")["accounts"][0]
    assert jan5["risk_events"] == [] and len(jan6["risk_events"]) == 1


def test_the_text_for_an_alert_is_one_line_per_account():
    from app.paper.summary import DaySummary

    item = DaySummary(
        "a", "Alpha", date(2026, 1, 5), "paper-live", 3, 2, 1, D("500"), D("40"), D("460"),
        None, 0, D("120"), [{"rule": "FEED_HALT", "decision": "HALT", "count": 2}],
        [{"ts": "t", "reason": "r"}],
    )
    lines = summary_text(date(2026, 1, 5), "paper-live", [item]).splitlines()
    assert lines[0] == "Daily summary 2026-01-05 (paper-live)"
    assert lines[1].startswith("Alpha: 3 trades (2 won, 1 lost); realized +460.00 (gross +500.00")
    assert "unrealized n/a" in lines[1] and "FEED_HALT 2" in lines[1] and "data gaps 1" in lines[1]


# The post-close send -----------------------------------------------------------------------------


AFTER_CLOSE = IST.localize(datetime(2026, 11, 26, 15, 40)).astimezone(UTC)  # Thursday


def _enable_summary(runner, on: bool = True) -> None:
    runner._settings = get_settings().model_copy(update={"alert_daily_summary": on})


def _runner_with_account(db: Session, session_factory, client: TestClient, auth_headers):
    from tests.test_live_subscriptions import _feed

    _account(client, auth_headers)
    runner = _runner(session_factory, _feed())
    _enable_summary(runner)
    return runner


def _install() -> tuple[FakeChannel, AlertService]:
    channel = FakeChannel()
    service = AlertService([channel])
    set_alerts(service)
    return channel, service


def test_the_summary_goes_out_once_after_15_35_ist(
    db: Session, session_factory, client: TestClient, auth_headers
):
    channel, service = _install()
    runner = _runner_with_account(db, session_factory, client, auth_headers)
    # The account has no paper-live deployment, so use mode filter all through a live deployment.
    from tests.test_live_steps import _contract, _deploy, _lot_history, _user
    from tests.test_live_steps import _dsl as live_dsl

    _lot_history(db)
    fut = _contract(db, "NIFTY-FUT-SUM", "35095")
    _deploy(db, _user(db), fut, live_dsl())

    runner.run_once(AFTER_CLOSE)
    runner.run_once(AFTER_CLOSE + timedelta(seconds=30))  # the next loop: already sent today
    settle(service)
    assert len(channel.sent) == 1
    title, body = channel.sent[0]
    assert title == "Daily summary 2026-11-26" and "Live NIFTY-FUT-SUM" in body
    assert db.get(SystemControl, SUMMARY_KEY).value == "2026-11-26"


def test_the_summary_is_not_sent_before_15_35_or_when_the_setting_is_off(
    db: Session, session_factory, client: TestClient, auth_headers
):
    channel, service = _install()
    runner = _runner_with_account(db, session_factory, client, auth_headers)
    runner.run_once(IST.localize(datetime(2026, 11, 26, 15, 34)).astimezone(UTC))
    _enable_summary(runner, on=False)
    runner.run_once(AFTER_CLOSE)
    settle(service)
    assert channel.sent == []


def test_the_summary_is_not_sent_on_a_weekend(
    db: Session, session_factory, client: TestClient, auth_headers
):
    channel, service = _install()
    runner = _runner_with_account(db, session_factory, client, auth_headers)
    runner.run_once(IST.localize(datetime(2026, 11, 28, 15, 40)).astimezone(UTC))  # Saturday
    settle(service)
    assert channel.sent == []


def test_a_restart_does_not_send_the_day_twice(
    db: Session, session_factory, client: TestClient, auth_headers
):
    from tests.test_live_steps import _contract, _deploy, _lot_history, _user
    from tests.test_live_steps import _dsl as live_dsl

    channel, service = _install()
    first = _runner_with_account(db, session_factory, client, auth_headers)
    _lot_history(db)
    _deploy(db, _user(db), _contract(db, "NIFTY-FUT-RESTART", "35096"), live_dsl())
    first.run_once(AFTER_CLOSE)

    from tests.test_live_subscriptions import _feed

    second = _runner(session_factory, _feed())  # a new process
    _enable_summary(second)
    second.run_once(AFTER_CLOSE + timedelta(minutes=5))
    settle(service)
    assert len(channel.sent) == 1


def test_a_summary_failure_is_recorded_and_does_not_stop_the_loop(
    db: Session, session_factory, client: TestClient, auth_headers, monkeypatch
):
    import app.live.runner as runner_module

    _install()
    runner = _runner_with_account(db, session_factory, client, auth_headers)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("db down")

    monkeypatch.setattr(runner_module, "summarize_user", boom)
    result = runner.run_once(AFTER_CLOSE)
    assert result == {"skipped": "outside the NSE session"}  # the loop went on to its own checks
    assert runner.last_error == "daily summary: RuntimeError"


def test_the_summary_event_is_never_throttled():
    from app.alerts.events import daily_summary

    assert daily_summary(date(2026, 11, 26), "x").throttle_seconds == 0
    assert daily_summary(date(2026, 11, 26), "x").kind == DAILY_SUMMARY
