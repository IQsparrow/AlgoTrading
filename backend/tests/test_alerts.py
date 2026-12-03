"""Alerts (Q5): channels, throttling, non-blocking delivery, hooks, and the API.

Every test uses a fake channel or a fake transport. Nothing here touches the network.
"""

from __future__ import annotations

import logging
import smtplib
import threading
import time
import urllib.error
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.alerts import service as alert_service
from app.alerts.channels import (
    SUBJECT_PREFIX,
    TELEGRAM_LIMIT,
    AlertSendError,
    EmailChannel,
    TelegramChannel,
    channels_from_settings,
)
from app.alerts.events import daily_loss, feed_halt, kill_switch
from app.alerts.service import (
    DAILY_LOSS,
    DEPLOYMENT_ERROR,
    FEED_HALT,
    KILL_SWITCH_OFF,
    KILL_SWITCH_ON,
    MAX_PENDING,
    TEST,
    TOKEN_EXPIRED,
    AlertEvent,
    AlertService,
    notify,
    set_alerts,
)
from app.core.config import Settings
from app.db.models import PaperDeployment
from app.live.steps import LiveHalt
from app.paper.risk import RULE_FEED_HALT
from tests.test_live_steps import NOW_END, _contract, _deploy, _dsl, _lot_history, _user
from tests.test_live_subscriptions import NOW, _live_deployment, _runner

pytestmark = pytest.mark.usefixtures("live_spots")

SECRET = "123456:SECRET-BOT-TOKEN"
PASSWORD = "smtp-p4ssw0rd"


class FakeChannel:
    def __init__(self, name: str = "fake", *, fail: Exception | None = None) -> None:
        self.name = name
        self.sent: list[tuple[str, str]] = []
        self.fail = fail
        self.gate: threading.Event | None = None

    def send(self, subject: str, body: str) -> None:
        if self.gate is not None:
            self.gate.wait(timeout=5)
        if self.fail is not None:
            raise self.fail
        self.sent.append((subject, body))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 26, 5, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def settle(service: AlertService, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while service.pending and time.monotonic() < deadline:
        time.sleep(0.01)
    assert service.pending == 0, "alert delivery did not finish"


def event(kind: str = FEED_HALT, subject: str = "s", **extra: Any) -> AlertEvent:
    return AlertEvent(kind, subject, "title", "body", **extra)


def install(*channels: FakeChannel, clock: Callable[[], datetime] | None = None) -> AlertService:
    service = AlertService(list(channels), clock=clock or Clock())
    set_alerts(service)
    return service


def kinds_sent(channel: FakeChannel) -> list[str]:
    return [subject for subject, _ in channel.sent]


# Service -------------------------------------------------------------------------------------


def test_an_alert_goes_to_every_configured_channel():
    first, second = FakeChannel("a"), FakeChannel("b")
    service = install(first, second)
    assert service.submit(event()) is True
    settle(service)
    assert first.sent == second.sent == [("title", "body")]


def test_one_failing_channel_does_not_stop_the_others_or_raise(caplog):
    bad = FakeChannel("bad", fail=AlertSendError("telegram: HTTPError 500"))
    good = FakeChannel("good")
    service = install(bad, good)
    with caplog.at_level(logging.WARNING):
        assert service.submit(event()) is True
        settle(service)
    assert good.sent == [("title", "body")]
    assert "failed on bad: telegram: HTTPError 500" in caplog.text


def test_a_channel_that_raises_something_unexpected_is_reported_by_class_only(caplog):
    bad = FakeChannel("bad", fail=RuntimeError(f"boom {SECRET}"))
    service = install(bad)
    with caplog.at_level(logging.WARNING):
        service.submit(event())
        settle(service)
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text


def test_the_same_event_is_sent_once_per_window_and_again_after_it():
    clock = Clock()
    channel = FakeChannel()
    service = install(channel, clock=clock)
    assert service.submit(event(FEED_HALT, "feed")) is True
    clock.advance(299)
    assert service.submit(event(FEED_HALT, "feed")) is False  # inside the 5 minutes
    clock.advance(2)
    assert service.submit(event(FEED_HALT, "feed")) is True  # window passed
    settle(service)
    assert len(channel.sent) == 2


def test_throttling_is_per_event_type_and_per_subject():
    channel = FakeChannel()
    service = install(channel)
    assert service.submit(event(FEED_HALT, "feed")) is True
    assert service.submit(event(TOKEN_EXPIRED, "feed")) is True  # another type
    assert service.submit(event(DEPLOYMENT_ERROR, "dep-1")) is True
    assert service.submit(event(DEPLOYMENT_ERROR, "dep-2")) is True  # another deployment
    assert service.submit(event(DEPLOYMENT_ERROR, "dep-1")) is False
    settle(service)
    assert len(channel.sent) == 4


def test_an_event_can_set_its_own_window():
    clock = Clock()
    service = install(FakeChannel(), clock=clock)
    assert service.submit(event(TEST, "t", throttle_seconds=0)) is True
    assert service.submit(event(TEST, "t", throttle_seconds=0)) is True  # never throttled
    assert service.submit(event(DAILY_LOSS, "a:day", throttle_seconds=86400)) is True
    clock.advance(3600)
    assert service.submit(event(DAILY_LOSS, "a:day", throttle_seconds=86400)) is False


def test_nothing_is_queued_without_a_channel():
    service = install()
    assert service.configured is False
    assert service.submit(event()) is False


def test_sending_does_not_wait_for_a_slow_channel():
    slow = FakeChannel("slow")
    slow.gate = threading.Event()
    service = install(slow)
    started = time.monotonic()
    assert service.submit(event()) is True
    assert time.monotonic() - started < 0.5  # returned while the channel is still blocked
    assert slow.sent == []
    slow.gate.set()
    settle(service)
    assert slow.sent == [("title", "body")]


def test_a_backed_up_queue_drops_alerts_instead_of_growing():
    stuck = FakeChannel("stuck")
    stuck.gate = threading.Event()
    service = AlertService([stuck], workers=1, clock=Clock())
    set_alerts(service)
    queued = [service.submit(event(FEED_HALT, f"s{i}")) for i in range(MAX_PENDING + 5)]
    assert queued.count(True) == MAX_PENDING
    stuck.gate.set()
    settle(service)


def test_notify_never_raises_even_when_the_service_does():
    class Broken(AlertService):
        def submit(self, item: AlertEvent) -> bool:
            raise RuntimeError(f"broken {SECRET}")

    set_alerts(Broken([FakeChannel()]))
    assert notify(event()) is False


def test_notify_uses_the_process_wide_service():
    channel = FakeChannel()
    service = install(channel)
    assert notify(event()) is True
    settle(service)
    assert len(channel.sent) == 1


# Channels ------------------------------------------------------------------------------------


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def test_no_settings_means_no_channels():
    assert channels_from_settings(_settings()) == []


def test_each_channel_needs_its_complete_block():
    assert channels_from_settings(_settings(telegram_bot_token=SECRET)) == []  # no chat id
    assert channels_from_settings(_settings(telegram_chat_id="42")) == []  # no token
    assert channels_from_settings(_settings(smtp_host="mail.test", smtp_from="a@x.test")) == []
    both = channels_from_settings(
        _settings(
            telegram_bot_token=SECRET,
            telegram_chat_id="42",
            smtp_host="mail.test",
            smtp_from="a@x.test",
            smtp_to="b@x.test, c@x.test",
        )
    )
    assert [c.name for c in both] == ["telegram", "email"]
    assert both[1].recipients == ("b@x.test", "c@x.test")  # type: ignore[union-attr]


def test_telegram_posts_the_message_and_trims_it_to_the_limit():
    calls: list[tuple[str, dict[str, str]]] = []

    def post(url: str, payload: dict[str, str], timeout: float) -> None:
        calls.append((url, payload))

    channel = TelegramChannel(SECRET, "42", post=post)
    channel.send("Feed halted", "x" * 10_000)
    url, payload = calls[0]
    assert url == f"https://api.telegram.org/bot{SECRET}/sendMessage"
    assert payload["chat_id"] == "42" and payload["text"].startswith("Feed halted\n")
    assert len(payload["text"]) == TELEGRAM_LIMIT


@pytest.mark.parametrize(
    "failure, expected",
    [
        (urllib.error.HTTPError("https://x", 401, "no", None, None), "telegram: HTTPError 401"),  # type: ignore[arg-type]
        (urllib.error.URLError(f"bad https://api.telegram.org/bot{SECRET}"), "telegram: URLError"),
        (TimeoutError(SECRET), "telegram: TimeoutError"),
    ],
)
def test_a_telegram_failure_never_carries_the_token(failure: Exception, expected: str):
    def post(url: str, payload: dict[str, str], timeout: float) -> None:
        raise failure

    with pytest.raises(AlertSendError) as caught:
        TelegramChannel(SECRET, "42", post=post).send("t", "b")
    assert str(caught.value) == expected
    assert SECRET not in str(caught.value) and SECRET not in repr(caught.value.__cause__)
    assert caught.value.__suppress_context__ is True


class FakeSmtp:
    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[str] = []
        self.message: EmailMessage | None = None
        self.fail_on = fail_on

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *exc: object) -> None:
        self.calls.append("quit")

    def starttls(self, **_: object) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login:{user}")
        if self.fail_on == "login":
            raise smtplib.SMTPAuthenticationError(535, f"bad credentials {password}".encode())

    def send_message(self, message: EmailMessage) -> None:
        self.calls.append("send")
        self.message = message


def _email(fake: FakeSmtp, **overrides: Any) -> EmailChannel:
    values: dict[str, Any] = {
        "host": "mail.test",
        "port": 587,
        "username": "robot",
        "password": PASSWORD,
        "sender": "algo@x.test",
        "recipients": ("me@x.test", "you@x.test"),
        "smtp": lambda host, port, timeout: fake,
    }
    return EmailChannel(**{**values, **overrides})


def test_email_uses_starttls_logs_in_and_sends_to_every_recipient():
    fake = FakeSmtp()
    _email(fake).send("Feed halted", "details")
    assert fake.calls == ["starttls", "login:robot", "send", "quit"]
    assert fake.message is not None
    assert fake.message["Subject"] == f"{SUBJECT_PREFIX}Feed halted"
    assert fake.message["To"] == "me@x.test, you@x.test"
    assert fake.message.get_content().strip() == "details"


def test_email_on_the_implicit_tls_port_does_not_start_tls_and_skips_an_empty_login():
    fake = FakeSmtp()
    _email(fake, port=465, username="").send("t", "b")
    assert fake.calls == ["send", "quit"]


def test_an_email_failure_never_carries_the_password():
    fake = FakeSmtp(fail_on="login")
    with pytest.raises(AlertSendError) as caught:
        _email(fake).send("t", "b")
    assert str(caught.value) == "email: SMTPAuthenticationError"
    assert PASSWORD not in str(caught.value) and PASSWORD not in repr(caught.value.__cause__)


# Hooks ---------------------------------------------------------------------------------------


def _quiet_runner(session_factory):
    from tests.test_live_subscriptions import _feed

    return _runner(session_factory, _feed())


def test_a_missing_session_alerts_token_expired_and_a_stale_feed_alerts_feed_halt(session_factory):
    channel = FakeChannel()
    service = install(channel)
    runner = _quiet_runner(session_factory)
    halt = LiveHalt(RULE_FEED_HALT, "feed stale: no message within the limit")

    runner._alert_halt(halt, True)  # no Flattrade session stored
    runner._sessions.store(token="t", client="c")
    runner._alert_halt(halt, True)
    settle(service)
    assert [s for s, _ in channel.sent] == [
        "Flattrade session missing or expired",
        "Feed halted: new entries blocked",
    ]


def test_no_halt_alert_without_a_deployment_or_for_other_halts(session_factory):
    channel = FakeChannel()
    service = install(channel)
    runner = _quiet_runner(session_factory)
    runner._alert_halt(LiveHalt(RULE_FEED_HALT, "stale"), False)  # nothing is running
    runner._alert_halt(None, True)  # no halt
    runner._alert_halt(LiveHalt("ENTRY_CUTOFF", "after the cut-off"), True)  # not an alert event
    settle(service)
    assert channel.sent == []


def test_run_once_alerts_while_a_live_deployment_runs_without_a_session(
    db: Session, session_factory
):
    channel = FakeChannel()
    service = install(channel)
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-ALERT", "35091")
    _deploy(db, user, fut, _dsl())  # a complete live deployment, so the step itself succeeds
    runner = _quiet_runner(session_factory)

    runner.run_once(NOW)
    runner.run_once(NOW + timedelta(seconds=5))  # the next loop: throttled, not repeated
    settle(service)
    assert [s for s, _ in channel.sent] == ["Flattrade session missing or expired"]


def test_a_failing_deployment_step_alerts_with_the_error_class_and_the_loop_continues(
    db: Session, session_factory, monkeypatch, caplog
):
    import app.live.runner as runner_module

    channel = FakeChannel()
    service = install(channel)
    user = _user(db)
    dep = _live_deployment(db, user, _contract(db, "NIFTY-FUT-ERR", "35092"), option=False)

    def boom(*args: Any, **kwargs: Any) -> None:
        raise ValueError(f"broker said {SECRET}")

    monkeypatch.setattr(runner_module, "step_live", boom)
    runner = _quiet_runner(session_factory)
    result = runner._step(db, db.get(PaperDeployment, dep.id), NOW, None, False)
    settle(service)

    assert result == {"error": "ValueError"}
    subject, body = channel.sent[0]
    assert subject == "Deployment error" and dep.id in body and "ValueError" in body
    assert SECRET not in body


def test_an_alert_failure_does_not_break_a_live_step(db: Session, session_factory):
    class Broken(AlertService):
        def submit(self, item: AlertEvent) -> bool:
            raise RuntimeError("down")

    set_alerts(Broken([FakeChannel()]))
    user = _user(db)
    _live_deployment(db, user, _contract(db, "NIFTY-FUT-OK", "35093"), option=False)
    runner = _quiet_runner(session_factory)
    summary = runner.run_once(NOW)  # the missing-session alert raises inside; the step still runs
    assert "deployments" in summary


def test_the_daily_loss_alert_is_once_per_account_per_day(db: Session):
    from app.live.steps import step_live
    from app.live.store import write_live_minutes
    from tests.test_live_steps import RULES, _deploy, _minutes, _price_path, _reload

    channel = FakeChannel()
    service = install(channel)
    _lot_history(db)
    user = _user(db)
    fut = _contract(db, "NIFTY-FUT-LOSS", "35094")
    dep = _deploy(db, user, fut, _dsl())
    dep.engine_state_json = {**dep.engine_state_json, "realized_by_day": {"2026-11-26": "-50000"}}
    db.commit()
    write_live_minutes(db, fut, _minutes(_price_path()))

    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    step_live(db, _reload(db, dep), now=NOW_END, halt=None, global_kill=False, rules=RULES)
    settle(service)
    assert [s for s, _ in channel.sent] == ["Daily loss limit hit: Live NIFTY-FUT-LOSS"]


def test_the_message_builders_name_the_state_and_scope():
    assert kill_switch(True, "global", "all accounts").kind == KILL_SWITCH_ON
    assert kill_switch(False, "global", "all accounts").kind == KILL_SWITCH_OFF
    assert feed_halt("feed stale").body.startswith("feed stale")
    assert daily_loss("A", "acct", date(2026, 11, 26)).subject == "acct:2026-11-26"


# Kill switch and API ---------------------------------------------------------------------------


def test_the_global_kill_switch_alerts_once_per_change(client: TestClient, auth_headers):
    channel = FakeChannel()
    service = install(channel)
    url = "/api/v1/system/kill-switch"
    assert client.put(url, json={"enabled": True}, headers=auth_headers).status_code == 200
    assert client.put(url, json={"enabled": True}, headers=auth_headers).status_code == 200
    assert client.put(url, json={"enabled": False}, headers=auth_headers).status_code == 200
    settle(service)
    assert kinds_sent(channel) == [
        "Kill switch ON: all accounts",
        "Kill switch OFF: all accounts",
    ]


def test_an_account_kill_switch_alerts_with_the_account_name(client: TestClient, auth_headers):
    channel = FakeChannel()
    service = install(channel)
    made = client.post(
        "/api/v1/paper/accounts", json={"name": "Alpha", "capital": "100000"}, headers=auth_headers
    )
    account_id = made.json()["id"]
    url = f"/api/v1/paper/accounts/{account_id}/kill-switch"
    client.post(url, json={"enabled": True}, headers=auth_headers)
    client.post(url, json={"enabled": True}, headers=auth_headers)  # no change: no alert
    settle(service)
    assert kinds_sent(channel) == ["Kill switch ON: Alpha"]


def test_the_status_route_lists_channels_and_never_a_secret(client: TestClient, auth_headers):
    install(FakeChannel("telegram"), FakeChannel("email"))
    body = client.get("/api/v1/alerts/status", headers=auth_headers).json()
    assert body["channels"] == ["telegram", "email"]
    assert body["throttle_seconds"] == 300 and body["daily_summary"] is False
    assert SECRET not in str(body)


def test_the_test_route_reports_each_channel(client: TestClient, auth_headers):
    good = FakeChannel("telegram")
    bad = FakeChannel("email", fail=AlertSendError("email: SMTPAuthenticationError"))
    install(good, bad)
    body = client.post("/api/v1/alerts/test", headers=auth_headers).json()
    assert body["configured"] is True
    assert body["results"] == [
        {"channel": "telegram", "ok": True, "error": ""},
        {"channel": "email", "ok": False, "error": "email: SMTPAuthenticationError"},
    ]
    assert good.sent[0][0] == "Test alert"


def test_the_test_route_is_not_throttled_and_says_so_when_nothing_is_configured(
    client: TestClient, auth_headers
):
    install(FakeChannel("telegram"))
    for _ in range(3):
        assert client.post("/api/v1/alerts/test", headers=auth_headers).json()["results"][0]["ok"]
    install()
    empty = client.post("/api/v1/alerts/test", headers=auth_headers).json()
    assert empty == {"configured": False, "results": []}


def test_the_alert_routes_need_a_login(client: TestClient):
    assert client.get("/api/v1/alerts/status").status_code == 401
    assert client.post("/api/v1/alerts/test").status_code == 401


def test_the_process_service_is_built_from_the_settings_when_none_is_installed(monkeypatch):
    set_alerts(None)
    monkeypatch.setattr(
        alert_service,
        "get_settings",
        lambda: _settings(telegram_bot_token=SECRET, telegram_chat_id="42"),
    )
    service = alert_service.get_alerts()
    assert [c.name for c in service.channels] == ["telegram"]
    set_alerts(None)


# The real transports ---------------------------------------------------------------------------


def test_the_default_http_post_sends_json_to_the_url():
    import json
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from app.alerts.channels import _post_json

    seen: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server's required name
            size = int(self.headers["Content-Length"])
            seen["body"] = json.loads(self.rfile.read(size))
            seen["type"] = self.headers["Content-Type"]
            seen["path"] = self.path
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args: object) -> None:
            return None

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        _post_json(f"http://127.0.0.1:{server.server_port}/botX/sendMessage", {"chat_id": "1"}, 3)
    finally:
        thread.join(timeout=3)
        server.server_close()
    assert seen == {
        "body": {"chat_id": "1"},
        "type": "application/json",
        "path": "/botX/sendMessage",
    }


def test_the_default_http_post_raises_on_a_server_error():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from app.alerts.channels import _post_json

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            self.send_response(500)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            return None

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        with pytest.raises(urllib.error.HTTPError):
            _post_json(f"http://127.0.0.1:{server.server_port}/x", {}, 3)
    finally:
        thread.join(timeout=3)
        server.server_close()


def test_the_default_smtp_factory_uses_implicit_tls_only_on_port_465(monkeypatch):
    from app.alerts import channels

    made: list[str] = []

    class Plain:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            made.append(f"plain:{port}")

    class Tls:
        def __init__(self, host: str, port: int, timeout: float, context: object) -> None:
            made.append(f"tls:{port}")

    monkeypatch.setattr(channels.smtplib, "SMTP", Plain)
    monkeypatch.setattr(channels.smtplib, "SMTP_SSL", Tls)
    channels._smtp_factory("mail.test", 587, 5.0)
    channels._smtp_factory("mail.test", 465, 5.0)
    assert made == ["plain:587", "tls:465"]
