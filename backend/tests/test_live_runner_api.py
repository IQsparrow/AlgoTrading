"""Runner and API for the live feed (D79-D81): cut-off, fallback, halts, login, redaction."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.time import IST
from app.db.models import Instrument, PaperDeployment, RiskEvent
from app.live import runtime as runtime_module
from app.live.errors import BrokerIPRejected
from app.live.fake_feed import FakeFeedTransport
from app.live.feed import FlattradeFeed, Frame
from app.live.flattrade_api import FlattradeClient
from app.live.quotes import QuoteBook, rules_from_settings
from app.live.runner import LiveRunner
from app.live.session import SessionStore
from app.live.steps import LiveHalt
from app.paper.risk import RULE_FEED_HALT

API = "/api/v1"
FIXTURE = Path(__file__).parent / "fixtures" / "fno" / "scrip_master_sample.csv"
OPEN = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)
LATE = IST.localize(datetime(2026, 11, 26, 15, 45)).astimezone(UTC)
NIGHT = IST.localize(datetime(2026, 11, 26, 20, 0)).astimezone(UTC)


class _Clock:
    def __init__(self, at: datetime) -> None:
        self.at = at

    def __call__(self) -> datetime:
        return self.at


def _runner(db_factory, sessions: SessionStore, quotes: QuoteBook, **overrides) -> LiveRunner:
    settings = get_settings()
    return LiveRunner(
        session_factory=db_factory,
        sessions=sessions,
        quotes=quotes,
        rules=rules_from_settings(settings),
        settings=settings,
        **overrides,
    )


@pytest.fixture
def live(session_factory):
    sessions = SessionStore(clock=lambda: OPEN)
    quotes = QuoteBook()
    runner = _runner(session_factory, sessions, quotes)
    feed = FlattradeFeed(
        url="wss://feed.test/",
        credentials=lambda: None,
        transport_factory=lambda: FakeFeedTransport([]),
        quotes=quotes,
        clock=lambda: OPEN,
        stale_seconds=10,
        on_applied=runner.on_quote_applied,
    )
    runner.attach(feed)
    return {"sessions": sessions, "quotes": quotes, "runner": runner, "feed": feed}


def test_nothing_runs_outside_the_nse_session(live):
    result = live["runner"].run_once(NIGHT)
    assert result == {"skipped": "outside the NSE session"}


def test_the_runner_writes_closed_minutes_from_applied_quotes(live, db: Session):
    fut = Instrument(
        symbol="NIFTY-FUT-2027-12-31-R",
        exchange="NSE",
        segment="FUT",
        name="r",
        underlying_symbol="NIFTY",
        expiry_date=datetime(2027, 12, 31).date(),
        lot_size=50,
        tick_size=Decimal("0.05"),
        instrument_token="35071",
        data_source="scrip_master",
        active=True,
    )
    db.add(fut)
    db.commit()
    runner = live["runner"]
    runner.watch([fut])
    feed = live["feed"]
    feed.state = "CONNECTED"
    for second, price in ((5, "100"), (30, "101")):
        feed.on_frame(
            f'{{"t":"tf","e":"NFO","tk":"35071","lp":"{price}","v":"100"}}',
            IST.localize(datetime(2026, 11, 26, 10, 0, second)).astimezone(UTC),
        )
    at = IST.localize(datetime(2026, 11, 26, 10, 1, 5)).astimezone(UTC)
    feed.on_frame('{"t":"hk"}', at)
    runner.run_once(at)

    from app.db.models import Candle

    minute = IST.localize(datetime(2026, 11, 26, 10, 0)).astimezone(UTC)
    bar = db.scalar(select(Candle).where(Candle.instrument_id == fut.id, Candle.timeframe == "1m"))
    assert bar is not None
    assert bar.ts_utc.replace(tzinfo=UTC) == minute
    assert (bar.open, bar.close) == (Decimal("100"), Decimal("101"))


def test_entries_stop_after_the_cut_off_and_the_reason_is_recorded(live):
    runner = live["runner"]
    live["sessions"].store(token="T", client="C")
    at = IST.localize(datetime(2026, 11, 26, 15, 10)).astimezone(UTC)
    live["feed"].state = "CONNECTED"
    live["feed"].last_message_at = at
    summary = runner.run_once(at)
    assert summary["halt"] == "entry cut-off reached; no new entries today"


def test_the_rest_fallback_pulls_quotes_while_the_socket_is_down(session_factory):
    calls: list[tuple[str, str]] = []

    def fetch(exchange: str, token: str) -> dict:
        calls.append((exchange, token))
        return {"lp": "100.5", "bp1": "100.4", "sp1": "100.6", "v": "7"}

    sessions = SessionStore(clock=lambda: OPEN)
    quotes = QuoteBook()
    def pull(exchange: str, token: str, now):
        data = fetch(exchange, token)
        quotes.apply(Frame(kind="tf", exchange=exchange, token=token, data=data), now)
        return quotes.get(exchange, token)

    runner = _runner(session_factory, sessions, quotes, pull_quote=pull)
    runner.watch(
        [Instrument(symbol="X", exchange="NSE", segment="FUT", name="x", instrument_token="1")]
    )
    pulled = runner._rest_fallback(OPEN)
    assert pulled == 1
    assert calls == [("NFO", "1")]
    quote = quotes.get("NFO", "1")
    assert quote is not None and quote.ltp == Decimal("100.5")


def test_only_one_process_takes_the_single_runner_lock(session_factory):
    sessions = SessionStore(clock=lambda: OPEN)
    first = _runner(session_factory, sessions, QuoteBook())
    engine = session_factory().get_bind()
    assert first.ensure_lock(engine) is True  # SQLite: a single process holds it
    assert first.owns_lock
    first.release_lock()
    assert first.owns_lock is False


def test_a_failing_deployment_is_isolated_and_reported(live, db: Session, monkeypatch):
    runner = live["runner"]

    def boom(*args, **kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr("app.live.runner.step_live", boom)
    db.add(
        PaperDeployment(
            account_id="missing",
            strategy_version_id="missing",
            instrument_id="missing",
            mode="paper-live",
            timeframe="5m",
            from_ts=OPEN,
            slippage_bps=Decimal("0"),
            cost_model_id="in_fno_v1",
            enabled=True,
            engine_state_json={},
        )
    )
    db.commit()
    result = runner.run_once(OPEN)
    assert any(v.get("error") == "RuntimeError" for v in result["deployments"].values())
    assert runner.last_error.endswith("RuntimeError")


# --- API -------------------------------------------------------------------


@pytest.fixture
def api_runtime(monkeypatch, live):
    settings = get_settings()
    monkeypatch.setattr(settings, "flattrade_api_key", "KEY-API")
    monkeypatch.setattr(settings, "flattrade_api_secret", _secret("SECRET-API"))
    client = FlattradeClient(
        settings, live["sessions"], http=httpx.Client(transport=_ok_transport())
    )
    rt = runtime_module.LiveRuntime(
        settings=settings,
        sessions=live["sessions"],
        quotes=live["quotes"],
        client=client,
        runner=live["runner"],
        feed=live["feed"],
    )
    monkeypatch.setattr(runtime_module, "_runtime", rt)
    return rt


def _secret(value: str):
    from pydantic import SecretStr

    return SecretStr(value)


def _ok_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if "apitoken" in str(request.url):
            return httpx.Response(200, json={"stat": "Ok", "token": "TOK-LOGIN", "client": "UCC9"})
        return httpx.Response(403, json={})

    return httpx.MockTransport(handler)


def test_login_url_needs_a_signed_in_user_and_the_app_key(
    client: TestClient, auth_headers, api_runtime
):
    assert client.get(f"{API}/broker/flattrade/login-url").status_code == 401
    body = client.get(f"{API}/broker/flattrade/login-url", headers=auth_headers).json()
    assert body["url"].startswith("https://auth.flattrade.in/?app_key=KEY-API")
    assert "SECRET" not in str(body)


def test_callback_accepts_both_parameter_names_and_redirects_without_the_token(
    client: TestClient, api_runtime
):
    for name in ("request_code", "code"):
        response = client.get(
            f"{API}/broker/flattrade/callback?{name}=CODE-OK", follow_redirects=False
        )
        assert response.status_code == 303
        assert response.headers["location"].endswith("?flattrade=connected")
        assert "TOK-LOGIN" not in response.headers["location"]
    assert api_runtime.sessions.current() is not None


def test_a_refused_callback_shows_the_ip_problem_and_keeps_no_session(
    client: TestClient, api_runtime, monkeypatch
):
    def refuse(request_code: str) -> None:
        raise BrokerIPRejected("Flattrade refused the login from this server's IP address.")

    monkeypatch.setattr(api_runtime.client, "exchange_code", refuse)
    response = client.get(f"{API}/broker/flattrade/callback?code=X", follow_redirects=False)
    assert "flattrade=error" in response.headers["location"]
    assert "IP" in response.headers["location"] or "%20IP" in response.headers["location"]
    assert api_runtime.sessions.current() is None


def test_status_never_contains_the_token_or_the_client_code(
    client: TestClient, auth_headers, api_runtime
):
    api_runtime.sessions.store(token="TOK-SHOWN?", client="UCC9")
    body = client.get(f"{API}/broker/flattrade/status", headers=auth_headers).json()
    text = str(body)
    assert "TOK-SHOWN" not in text
    assert "UCC9" not in text
    assert body["session"]["connected"] is True


def test_diagnostics_returns_raw_fields_and_never_the_session(
    client: TestClient, auth_headers, api_runtime
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/GetQuotes"):
            return httpx.Response(
                200, json={"stat": "Ok", "ft": "26-11-2026 09:30:00", "lp": "101.5"}
            )
        if request.url.path.endswith("/TPSeries"):
            return httpx.Response(200, json=[{"stat": "Ok", "time": "26-11-2026 09:30:00"}])
        return httpx.Response(404)

    api_runtime.client = FlattradeClient(
        get_settings(),
        api_runtime.sessions,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    api_runtime.sessions.store(token="TOK-DIAG", client="UCC9")
    response = client.get(
        f"{API}/broker/flattrade/diagnostics?instrument_token=35001&exch=NFO", headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["quotes"]["lp"] == "101.5"
    assert body["quotes"]["ft"] == "26-11-2026 09:30:00"
    assert body["series_rows"] == 1
    assert "TOK-DIAG" not in response.text
    assert "UCC9" not in response.text


def test_logout_clears_the_session(client: TestClient, auth_headers, api_runtime):
    api_runtime.sessions.store(token="T", client="C")
    assert client.post(f"{API}/broker/flattrade/logout", headers=auth_headers).status_code == 200
    assert api_runtime.sessions.current() is None


def test_global_kill_switch_api_is_signed_in_strict_and_logged(
    client: TestClient, auth_headers, db: Session
):
    assert client.get(f"{API}/system/kill-switch").status_code == 401
    assert client.get(f"{API}/system/kill-switch", headers=auth_headers).json() == {
        "enabled": False
    }
    assert (
        client.put(f"{API}/system/kill-switch", headers=auth_headers, json={"enabled": True}).json()
        == {"enabled": True}
    )
    assert (
        client.put(
            f"{API}/system/kill-switch", headers=auth_headers, json={"enabled": True, "x": 1}
        ).status_code
        == 422
    )


def test_a_manual_step_on_a_live_deployment_is_refused(db: Session):
    from app.db.models import User
    from app.paper.service import create_account, step_deployment

    user = User(email="manual@local", password_hash="x")
    db.add(user)
    db.commit()
    account = create_account(db, user, name="M", capital=Decimal("1000"))
    dep = PaperDeployment(
        account_id=account.id,
        strategy_version_id="none",
        instrument_id="none",
        mode="paper-live",
        timeframe="5m",
        from_ts=OPEN,
        slippage_bps=Decimal("0"),
        cost_model_id="in_fno_v1",
        enabled=True,
        engine_state_json={},
    )
    db.add(dep)
    db.commit()
    with pytest.raises(ValidationError, match="live feed runner"):
        step_deployment(db, user, dep.id)


def test_the_scrip_master_is_imported_once_per_trading_day_before_the_session(session_factory):
    calls: list[int] = []
    text = FIXTURE.read_text(encoding="utf-8")

    def fetch() -> str:
        calls.append(1)
        return text

    sessions = SessionStore(clock=lambda: OPEN)
    runner = _runner(session_factory, sessions, QuoteBook(), fetch_master=fetch)
    early = IST.localize(datetime(2026, 11, 26, 8, 50)).astimezone(UTC)
    assert runner.run_once(early) == {"skipped": "outside the NSE session"}
    runner.run_once(early + timedelta(seconds=30))
    assert len(calls) == 1  # the same day is not downloaded again
    db = session_factory()
    try:
        count = db.scalar(
            select(func.count())
            .select_from(Instrument)
            .where(Instrument.data_source == "scrip_master")
        )
    finally:
        db.close()
    assert count == 3


def test_halt_events_are_written_once_per_transition(live, db: Session):
    runner = live["runner"]
    dep = PaperDeployment(
        id="dep-halt",
        account_id="acc-halt",
        strategy_version_id="v",
        instrument_id="i",
        mode="paper-live",
        timeframe="5m",
        from_ts=OPEN,
        slippage_bps=Decimal("0"),
        cost_model_id="in_fno_v1",
        enabled=True,
        engine_state_json={},
    )
    feed_halt = LiveHalt(RULE_FEED_HALT, "feed stale: no message within the limit")
    runner._record_halt(db, dep, feed_halt, OPEN)
    runner._record_halt(db, dep, feed_halt, OPEN)  # same state: no second row
    runner._record_halt(db, dep, None, OPEN)  # cleared
    runner._record_halt(db, dep, feed_halt, OPEN)  # a new transition writes again
    rows = db.scalars(select(RiskEvent).where(RiskEvent.deployment_id == "dep-halt")).all()
    assert [r.rule for r in rows] == [RULE_FEED_HALT, RULE_FEED_HALT]
