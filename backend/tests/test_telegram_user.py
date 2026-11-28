"""User-account Telegram reader (D110, docs/27 section 9): the login in steps, the read-only
gate, linked chats only, flood waits, a revoked session, the owner's switch and isolation.

`FakeTelegram` stands where the client library would be. Nothing here contacts Telegram."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.brokers import crypto
from app.core.config import Settings, get_settings
from app.core.time import as_utc
from app.db.models import ExternalSignal, TelegramChat, TelegramConnection, TelegramLink
from app.signals import service as signal_service
from app.telegram import registry, service, user_account, user_client, user_login
from app.telegram.contract import Credentials, ReaderError
from app.telegram.poller import TelegramPoller
from app.telegram.user_account import UserAccountReader
from app.telegram.user_client import ALLOWED_CALLS, ApiKeys, ClientError, ReadOnlyTelegram, _Gate
from tests.telegram_kit import assert_conforms
from tests.test_paper_api import _account, _insert, _market, _version
from tests.test_signals import _deploy, _wide_stop_dsl
from tests.test_telegram import TG, _count, _link, _log, _other_user

API_ID = "2468013"
API_HASH = "0123456789abcdef0123456789abcdef"
PHONE = "+919812345670"
CODE = "24680"
TWO_STEP = "correct horse battery staple"
ME = 555000111
CHANNEL, GROUP, STRANGER = -1001111111111, -4222222, -1003333333333
CHANNEL_REF, GROUP_REF, STRANGER_REF = "c:1111111111:777000999", "g:4222222", "c:3333333333:5"
FORBIDDEN_CALLS = (
    "send_message",
    "send_file",
    "send_read_acknowledge",
    "forward_messages",
    "edit_message",
    "delete_messages",
    "delete_dialog",
    "download_media",
    "download_profile_photo",
    "get_participants",
    "edit_permissions",
    "kick_participant",
    "pin_message",
)


# ------------------------------------------------------------------ the fake library


class RPCError(Exception):
    pass


class FloodError(RPCError):
    pass


class FloodWaitError(FloodError):
    def __init__(self, seconds: int) -> None:
        super().__init__(f"A wait of {seconds} seconds is required (caused by a secret request)")
        self.seconds = seconds


class UnauthorizedError(RPCError):
    pass


class SessionPasswordNeededError(UnauthorizedError):
    pass


class AuthKeyUnregisteredError(UnauthorizedError):
    pass


class PhoneCodeInvalidError(RPCError):
    pass


class PhoneCodeExpiredError(RPCError):
    pass


class PasswordHashInvalidError(RPCError):
    pass


class PhoneNumberInvalidError(RPCError):
    pass


class ApiIdInvalidError(RPCError):
    pass


class ChannelPrivateError(RPCError):
    pass


def _row(message_id: int, text: str, at: datetime, **extra) -> SimpleNamespace:
    values = {"id": message_id, "message": text, "date": at, "edit_date": None, "fwd_from": None}
    return SimpleNamespace(**{**values, **extra})


class FakeTelegram:
    """One pretend Telegram account. `calls` is every library call the app made."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self.forbidden: list[str] = []
        self.two_step: str | None = None
        self.user_id = ME
        self.made = 0
        self.unfinished: dict[str, str] = {}  # session -> code hash
        self.needs_password: set[str] = set()
        self.live: set[str] = set()  # sessions Telegram accepts
        self.logged_out: list[str] = []
        self.errors: dict[str, list[Exception]] = {}
        self.history: dict[str, list[SimpleNamespace]] = {}
        entity = SimpleNamespace
        self.dialogs = [
            SimpleNamespace(
                id=CHANNEL,
                name="Paid signals",
                is_user=False,
                is_group=False,
                is_channel=True,
                entity=entity(id=1111111111, access_hash=777000999, broadcast=True),
            ),
            SimpleNamespace(
                id=GROUP,
                name="Friends\nroom",
                is_user=False,
                is_group=True,
                is_channel=False,
                entity=entity(id=4222222),
            ),
            SimpleNamespace(
                id=STRANGER,
                name="Other channel",
                is_user=False,
                is_group=False,
                is_channel=True,
                entity=entity(id=3333333333, access_hash=5, broadcast=True),
            ),
            SimpleNamespace(
                id=900900900,
                name="Alice Contact",
                is_user=True,
                is_group=False,
                is_channel=False,
                entity=entity(id=900900900, access_hash=42),
            ),
        ]

    def make(self, session: str, api_id: int, api_hash: str) -> FakeRaw:
        return FakeRaw(self, session)

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls]

    def count(self, name: str) -> int:
        return self.names().count(name)

    def fail(self, name: str, error: Exception) -> None:
        self.errors.setdefault(name, []).append(error)


class FakeRaw:
    def __init__(self, world: FakeTelegram, session: str) -> None:
        self.world = world
        self.text = session
        self.session = SimpleNamespace(save=lambda: self.text)

    def _note(self, name: str, *args, **kwargs) -> None:
        self.world.calls.append((name, args, kwargs))
        queued = self.world.errors.get(name)
        if queued:
            raise queued.pop(0)

    async def connect(self) -> None:
        self._note("connect")
        if not self.text:
            self.world.made += 1
            self.text = f"1SESSION{self.world.made}secretAUTHKEY"

    def disconnect(self) -> None:
        self._note("disconnect")

    async def send_code_request(self, phone: str):
        self._note("send_code_request", phone)
        code_hash = f"hash{self.world.made}SECRET"
        self.world.unfinished[self.text] = code_hash
        return SimpleNamespace(phone_code_hash=code_hash)

    async def sign_in(self, phone=None, code=None, *, password=None, phone_code_hash=None):
        self._note("sign_in", phone, code, password=password, phone_code_hash=phone_code_hash)
        world = self.world
        if password is not None:
            assert self.text in world.needs_password
            if password != world.two_step:
                raise PasswordHashInvalidError(f"CheckPasswordRequest(password={password})")
        else:
            assert world.unfinished.get(self.text) == phone_code_hash
            if code != CODE:
                raise PhoneCodeInvalidError(f"SignInRequest(phone={phone}, code={code})")
            if world.two_step is not None:
                world.needs_password.add(self.text)
                raise SessionPasswordNeededError("two-step is on")
        world.live.add(self.text)
        return SimpleNamespace(id=world.user_id, username="reader_account", first_name="Reader")

    async def get_me(self):
        self._note("get_me")
        if self.text not in self.world.live:
            return None
        return SimpleNamespace(id=self.world.user_id, username="reader_account", first_name="R")

    async def get_dialogs(self, limit=None):
        self._note("get_dialogs", limit=limit)
        self._alive()
        return list(self.world.dialogs)

    async def get_messages(self, peer, limit=None):
        self._note("get_messages", peer, limit=limit)
        self._alive()
        rows = sorted(self.world.history.get(peer, []), key=lambda r: r.id, reverse=True)
        return rows[:limit]

    async def log_out(self) -> bool:
        self._note("log_out")
        self.world.live.discard(self.text)
        self.world.logged_out.append(self.text)
        return True

    def _alive(self) -> None:
        if self.text not in self.world.live:
            raise AuthKeyUnregisteredError(f"the key {self.text} is not registered")

    def __getattr__(self, name: str):
        """Anything else the library could do. Reaching it at all is a failure."""
        self.world.forbidden.append(name)
        raise AssertionError(f"the app reached the library call {name}")


# ------------------------------------------------------------------ fixtures and helpers


@pytest.fixture
def now(monkeypatch):
    box = {"now": datetime(2026, 3, 2, 4, 0, tzinfo=UTC)}
    for module in (service, user_login, signal_service):
        monkeypatch.setattr(module, "now_utc", lambda: box["now"])
    return box


@pytest.fixture
def world(monkeypatch, now):
    """The user reader switched on, with the fake library in place of the real one."""
    fake = FakeTelegram()
    reader = registry.get("user_account")
    monkeypatch.setattr(get_settings(), "telegram_user_reader_enabled", True)
    monkeypatch.setattr(reader.client, "make_raw", fake.make)
    monkeypatch.setattr(reader.client, "make_peer", lambda ref: ref)
    monkeypatch.setattr(reader.client, "pause", 0.0)
    monkeypatch.setattr(reader, "clock", lambda: now["now"])
    monkeypatch.setattr(user_login, "_pending", {})
    monkeypatch.setattr(user_login, "_not_before", {})
    monkeypatch.setattr(service, "_last_chat_list", {})
    return fake


def _start(client, headers, **changes):
    body = {"api_id": API_ID, "api_hash": API_HASH, "phone": PHONE, **changes}
    return client.post(f"{TG}/login/start", json=body, headers=headers)


def _code(client, headers, code: str = CODE):
    return client.post(f"{TG}/login/code", json={"code": code}, headers=headers)


def _password(client, headers, password: str = TWO_STEP):
    return client.post(f"{TG}/login/password", json={"password": password}, headers=headers)


def _login(client, headers) -> dict:
    assert _start(client, headers).status_code == 200
    done = _code(client, headers)
    assert done.status_code == 200 and done.json()["step"] == "done", done.text
    return done.json()["connection"]


def _row_of(db) -> TelegramConnection:
    db.expire_all()
    row = db.scalar(select(TelegramConnection))
    assert row is not None
    return row


def _stored(db) -> dict[str, str]:
    return crypto.decrypt(get_settings(), _row_of(db).secrets_encrypted)


@pytest.fixture
def acct(client, auth_headers, instrument, db, session_factory, world, now):
    """Logged in, with an outside-signal deployment and a poller on the test clock."""
    bars = _market()
    _insert(db, instrument, bars)
    account_id = _account(client, auth_headers)
    version_id = _version(client, auth_headers, _wide_stop_dsl())
    dep = _deploy(client, auth_headers, account_id, version_id, instrument)
    now["now"] = bars[4].ts + timedelta(minutes=7)
    _login(client, auth_headers)
    poller = TelegramPoller(session_factory=session_factory, settings=get_settings())

    def poll(seconds: int = 30) -> dict:
        """Move the clock on and read once. Returns the one connection's summary."""
        now["now"] += timedelta(seconds=seconds)
        return next(iter(poller.run_once(now["now"]).values()))

    def post(ref: str, message_id: int, text: str, ago: int = 5, **extra) -> None:
        at = now["now"] - timedelta(seconds=ago)
        world.history.setdefault(ref, []).append(_row(message_id, text, at, **extra))

    return SimpleNamespace(dep_id=dep["id"], poll=poll, post=post, world=world, now=now)


@pytest.fixture
def linked(client, auth_headers, acct) -> str:
    made = _link(client, auth_headers, acct.dep_id, chat=CHANNEL)
    assert made.status_code == 201, made.text
    acct.now["now"] += timedelta(seconds=10)
    return made.json()["id"]


# ------------------------------------------------------------------ the owner's switch


def test_the_user_reader_is_off_by_default_and_not_offered(client, auth_headers, monkeypatch):
    assert Settings.model_fields["telegram_user_reader_enabled"].default is False
    assert get_settings().telegram_user_reader_enabled is False
    fake = FakeTelegram()
    monkeypatch.setattr(registry.get("user_account").client, "make_raw", fake.make)
    readers = client.get(f"{TG}/readers", headers=auth_headers).json()["items"]
    assert [r["id"] for r in readers] == ["bot_api"]
    status = client.get(f"{TG}/status", headers=auth_headers).json()
    assert status["user_reader_enabled"] is False and status["login"]["enabled"] is False
    for response in (
        _start(client, auth_headers),
        _code(client, auth_headers),
        _password(client, auth_headers),
    ):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "TELEGRAM_USER_READER_OFF"
    saved = client.put(
        f"{TG}/connection",
        json={"reader_id": "user_account", "values": {"api_id": API_ID, "api_hash": API_HASH}},
        headers=auth_headers,
    )
    assert saved.status_code == 422
    assert fake.calls == []


def test_the_reader_is_offered_with_its_warning_when_switched_on(client, auth_headers, world):
    readers = client.get(f"{TG}/readers", headers=auth_headers).json()["items"]
    mine = next(r for r in readers if r["id"] == "user_account")
    assert mine["interactive_login"] is True and mine["linked_chats_only"] is True
    assert mine["max_linked_chats"] == 10 and mine["min_poll_seconds"] == 30
    for words in ("whole account", "limited or banned", "paid signal channel", "separate"):
        assert words in mine["warning"]
    # It is connected by logging in, never by saving values.
    saved = client.put(
        f"{TG}/connection",
        json={"reader_id": "user_account", "values": {"api_id": API_ID, "api_hash": API_HASH}},
        headers=auth_headers,
    )
    assert saved.status_code == 422 and "login steps" in saved.json()["error"]["message"]
    assert world.calls == []


def test_switched_off_later_nothing_is_read_or_asked(
    client, auth_headers, acct, linked, db, monkeypatch
):
    acct.post(CHANNEL_REF, 1, "buy")
    monkeypatch.setattr(get_settings(), "telegram_user_reader_enabled", False)
    asked = len(acct.world.calls)
    assert acct.poll() == {"skipped": "this reader is switched off"}
    checked = client.post(f"{TG}/connection/check", headers=auth_headers).json()
    assert checked["ok"] is False and "switched off" in checked["message"]
    assert client.post(f"{TG}/chats/load", headers=auth_headers).status_code == 422
    shown = client.get(f"{TG}/connection", headers=auth_headers).json()["connection"]
    assert shown["reader_enabled"] is False and shown["interactive_login"] is True
    assert len(acct.world.calls) == asked and _count(db, ExternalSignal) == 0


# ------------------------------------------------------------------ the login


def test_login_code_then_two_step_password_and_nothing_secret_is_kept_or_shown(
    client, auth_headers, world, db, caplog
):
    caplog.set_level("DEBUG")
    world.two_step = TWO_STEP
    bodies = []

    started = _start(client, auth_headers)
    assert started.status_code == 200, started.text
    assert started.json()["step"] == "code" and started.json()["pending"] is True
    assert started.json()["expires_in_seconds"] == 300
    assert world.names() == ["connect", "send_code_request", "disconnect"]
    bodies.append(started.text)

    wrong = _code(client, auth_headers, "11111")
    assert wrong.status_code == 422 and wrong.json()["error"]["details"] == {"tries_left": 2}
    bodies.append(wrong.text)
    bodies.append(_password(client, auth_headers).text)  # too early: a code is expected first
    assert world.count("sign_in") == 1

    coded = _code(client, auth_headers)
    assert coded.status_code == 200 and coded.json()["step"] == "password", coded.text
    assert "connection" not in coded.json() and _count(db, TelegramConnection) == 0
    bodies.append(coded.text)

    bad = _password(client, auth_headers, "wrong two-step secret")
    assert bad.status_code == 422 and bad.json()["error"]["details"] == {"tries_left": 2}
    bodies.append(bad.text)
    done = _password(client, auth_headers)
    assert done.status_code == 200 and done.json()["step"] == "done", done.text
    bodies.append(done.text)

    shown = done.json()["connection"]
    assert shown["reader_id"] == "user_account" and shown["state"] == "ok"
    assert shown["account_key"] == f"user:{ME}" and shown["account_name"] == "reader_account"
    assert shown["secrets_set"] == ["api_hash", "api_id"]
    assert done.json()["pending"] is False and user_login._pending == {}

    # Stored: the session, encrypted. Never the password, the code or the phone number.
    stored = _stored(db)
    session = stored["session"]
    assert session in world.live and sorted(stored) == ["api_hash", "api_id", "session", "user_id"]
    row = _row_of(db)
    columns = [str(getattr(row, c.name)) for c in TelegramConnection.__table__.columns]
    for path in ("connection", "status", "readers", "login", "chats", "links"):
        bodies.append(client.get(f"{TG}/{path}", headers=auth_headers).text)
    bodies.append(client.post(f"{TG}/connection/check", headers=auth_headers).text)
    secrets = (session, "AUTHKEY", API_HASH, PHONE, TWO_STEP, "wrong two-step secret", "SECRET")
    for secret in secrets:
        assert all(secret not in body for body in bodies), secret
        assert all(secret not in column for column in columns), secret
        assert secret not in caplog.text, secret
    assert CODE not in caplog.text and all(CODE not in column for column in columns)
    # The password reached the library once per try and nothing else.
    given = [kwargs["password"] for name, _, kwargs in world.calls if name == "sign_in"]
    assert given == [None, None, "wrong two-step secret", TWO_STEP]


def test_login_without_two_step_ends_at_the_code(client, auth_headers, world, db):
    shown = _login(client, auth_headers)
    assert shown["account_key"] == f"user:{ME}"
    assert _password(client, auth_headers).status_code == 422  # nothing is waiting any more
    assert world.count("sign_in") == 1
    assert client.post(f"{TG}/connection/check", headers=auth_headers).json()["ok"] is True


def test_the_waiting_login_is_encrypted_expires_and_is_never_plain(
    client, auth_headers, user, world, now
):
    assert _start(client, auth_headers).status_code == 200
    pending = user_login._pending[user.id]
    for secret in (API_HASH, PHONE, "AUTHKEY", "SECRET"):
        assert secret not in repr(pending)
    opened = crypto.decrypt(get_settings(), pending.sealed)
    assert opened["phone"] == PHONE and "AUTHKEY" in opened["session"]

    now["now"] += timedelta(seconds=299)
    assert client.get(f"{TG}/login", headers=auth_headers).json()["expires_in_seconds"] == 1
    now["now"] += timedelta(seconds=1)
    late = _code(client, auth_headers)
    assert late.status_code == 422 and "expired" in late.json()["error"]["message"]
    assert world.count("sign_in") == 0  # an expired login never reaches Telegram
    assert user_login._pending == {}
    assert client.get(f"{TG}/login", headers=auth_headers).json()["pending"] is False


def test_three_wrong_codes_throw_the_login_away(client, auth_headers, world):
    _start(client, auth_headers)
    assert [_code(client, auth_headers, "00000").status_code for _ in range(3)] == [422] * 3
    assert user_login._pending == {}
    again = _code(client, auth_headers)  # even the right code: there is no login any more
    assert again.status_code == 422 and world.count("sign_in") == 3


def test_a_malformed_code_or_values_never_reach_telegram(client, auth_headers, world):
    for changes in ({"api_id": "abc"}, {"api_hash": "short"}, {"phone": "9812345670"}):
        refused = _start(client, auth_headers, **changes)
        assert refused.status_code == 422
        assert all(str(v) not in refused.text for v in changes.values())
    assert world.calls == []
    _start(client, auth_headers)
    assert _code(client, auth_headers, "12ab").status_code == 422
    assert _code(client, auth_headers, "").status_code == 422
    assert world.count("sign_in") == 0
    assert client.get(f"{TG}/login", headers=auth_headers).json()["tries_left"] == 3
    assert client.delete(f"{TG}/login", headers=auth_headers).status_code == 204
    assert user_login._pending == {}


def test_telegram_refusals_at_login_are_plain_and_quote_nothing(client, auth_headers, world, now):
    world.fail("send_code_request", PhoneNumberInvalidError(f"SendCodeRequest(phone={PHONE})"))
    refused = _start(client, auth_headers)
    assert refused.status_code == 422 and PHONE not in refused.text
    now["now"] += timedelta(seconds=61)
    world.fail("send_code_request", ApiIdInvalidError(f"api_hash={API_HASH}"))
    refused = _start(client, auth_headers)
    assert refused.status_code == 422 and API_HASH not in refused.text
    now["now"] += timedelta(seconds=61)
    world.fail("connect", OSError(f"cannot reach dc for {PHONE}"))
    down = _start(client, auth_headers)
    assert down.status_code == 502 and down.json()["error"]["code"] == "TELEGRAM_UNAVAILABLE"
    assert PHONE not in down.text and "OSError" in down.text


def test_a_flood_wait_at_login_is_kept_in_full(client, auth_headers, world, now):
    world.fail("send_code_request", FloodWaitError(7200))
    told = _start(client, auth_headers)
    assert told.status_code == 429 and told.json()["error"]["code"] == "TELEGRAM_WAIT"
    assert told.json()["error"]["details"] == {"retry_after_seconds": 7200}
    asked = len(world.calls)
    now["now"] += timedelta(seconds=7199)
    early = _start(client, auth_headers)
    assert early.status_code == 429 and len(world.calls) == asked  # never asked early
    assert client.get(f"{TG}/login", headers=auth_headers).json()["next_code_request_in_seconds"]
    now["now"] += timedelta(seconds=2)
    assert _start(client, auth_headers).status_code == 200

    # The app's own spacing: one code request a minute.
    asked = world.count("send_code_request")
    assert _start(client, auth_headers).status_code == 429
    assert world.count("send_code_request") == asked


# ------------------------------------------------------------------ read-only by construction


def test_the_client_wrapper_has_no_sending_or_joining_call():
    public = {n for n in vars(ReadOnlyTelegram) if not n.startswith("_") and n != "timeout"}
    methods = {n for n in public if callable(getattr(ReadOnlyTelegram, n))}
    assert methods - {"make_raw", "make_peer"} == {
        "request_code",
        "submit_code",
        "submit_password",
        "who",
        "chats",
        "history",
        "end_session",
    }
    assert ALLOWED_CALLS == {
        "connect",
        "disconnect",
        "send_code_request",
        "sign_in",
        "get_me",
        "get_dialogs",
        "get_messages",
        "log_out",
    }
    banned = ("message", "file", "forward", "edit", "delete", "join", "leave", "invite", "read")
    banned += ("download", "contact", "participant", "kick", "pin", "upload", "action")
    for name in ALLOWED_CALLS - {"get_messages"}:
        assert not any(word in name for word in banned), name


def test_the_gate_refuses_every_library_call_that_is_not_a_read():
    fake = FakeTelegram()
    gate = _Gate(FakeRaw(fake, "s"))
    for name in (*FORBIDDEN_CALLS, "session", "world", "__call__", "_sender", "invoke"):
        with pytest.raises(AttributeError):
            getattr(gate, name)
    assert not callable(gate)  # the library's raw-request door (client(request)) is shut too
    assert fake.forbidden == [] and fake.calls == []  # refused before the library is touched
    assert callable(gate.get_messages) and gate.session_text() == "s"


def test_the_source_reaches_the_library_only_through_the_gate():
    folder = Path(user_client.__file__).parent
    for path in sorted(folder.glob("*.py")):
        tree = ast.parse(path.read_text())
        imports = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            and "telethon" in (getattr(node, "module", None) or node.names[0].name)
        ]
        if path.name != "user_client.py":
            assert imports == [], f"{path.name} imports the client library"
            continue
        top_level = [node for node in tree.body if node in imports]
        assert top_level == []  # only inside the two factory functions: imported when used
        names = sorted(alias.name for node in imports for alias in node.names)
        assert names == ["StringSession", "TelegramClient", "types"]  # no raw request classes
        used = {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "gate"
        }
        assert used <= ALLOWED_CALLS | {"session_text"}
        identifiers = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
            n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
        }
        assert identifiers.isdisjoint(FORBIDDEN_CALLS)
        assert not any(name.endswith("Request") for name in identifiers)


def test_the_app_starts_without_importing_the_client_library():
    probe = "import sys, app.main, app.telegram.user_login; print('telethon' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parents[1],
        timeout=120,
    )
    assert out.returncode == 0, out.stderr[-500:]
    assert out.stdout.strip().endswith("False")


def test_the_allowed_calls_exist_in_the_real_library_and_no_connection_is_opened():
    telethon = pytest.importorskip("telethon")
    for name in ALLOWED_CALLS:
        assert callable(getattr(telethon.TelegramClient, name)), name
    built = user_client._library_client("", 12345, "0" * 32)  # building opens no connection
    assert built.is_connected() is False and built.flood_sleep_threshold == 0
    assert type(user_client._library_peer(CHANNEL_REF)).__name__ == "InputPeerChannel"
    assert type(user_client._library_peer(GROUP_REF)).__name__ == "InputPeerChat"
    errors = telethon.errors
    for kind, names in user_client._ERRORS:
        for name in names:
            assert hasattr(errors, name) or hasattr(errors.rpcbaseerrors, name), (kind, name)
    assert hasattr(errors, user_client._PASSWORD_NEEDED)
    assert user_client._translate(errors.FloodWaitError(request=None, capture=77)).seconds == 77
    assert user_client._translate(errors.SessionRevokedError(request=None)).kind == "unauthorized"


def test_the_registered_client_is_blocked_in_tests():
    reader = registry.get("user_account")
    with pytest.raises(ClientError) as caught:
        reader.client.who(ApiKeys(1, "h"), "s")
    assert caught.value.kind == "unavailable" and caught.value.detail == "AssertionError"


@pytest.mark.parametrize(
    ("error", "kind", "seconds"),
    [
        (FloodWaitError(4000), "flood_wait", 4000),
        (FloodError("FLOOD"), "flood_wait", None),
        (PhoneCodeInvalidError("code=24680"), "code_invalid", None),
        (PhoneCodeExpiredError("x"), "code_expired", None),
        (PasswordHashInvalidError("password=hunter2"), "password_invalid", None),
        (PhoneNumberInvalidError(PHONE), "phone_invalid", None),
        (ApiIdInvalidError(API_HASH), "api_invalid", None),
        (AuthKeyUnregisteredError("key"), "unauthorized", None),
        (SessionPasswordNeededError("x"), "unauthorized", None),
        (TimeoutError("dc 5 for " + PHONE), "unavailable", None),
    ],
)
def test_library_errors_become_kinds_and_their_text_is_dropped(error, kind, seconds):
    fake = FakeTelegram()
    fake.fail("get_dialogs", error)
    fake.live.add("s")
    client = ReadOnlyTelegram(make_raw=fake.make, make_peer=lambda ref: ref, pause=0)
    with pytest.raises(ClientError) as caught:
        client.chats(ApiKeys(1, API_HASH), "s", 10)
    assert caught.value.kind == kind and caught.value.seconds == seconds
    assert caught.value.__cause__ is None and str(caught.value) == kind
    for secret in (PHONE, API_HASH, "hunter2", "24680"):
        assert secret not in repr(caught.value) + caught.value.detail
    assert fake.names()[-1] == "disconnect"  # the connection is always closed


def test_the_reader_passes_the_conformance_kit():
    fake = FakeTelegram()
    fake.live.add("1SESSIONsecretAUTHKEY")
    at = datetime.now(UTC)
    fake.history[CHANNEL_REF] = [_row(7, "buy", at), _row(8, "sell", at)]
    reader = UserAccountReader(
        client=ReadOnlyTelegram(make_raw=fake.make, make_peer=lambda ref: ref, pause=0)
    )
    sample = {
        "api_id": API_ID,
        "api_hash": API_HASH,
        "phone": PHONE,
        "session": "1SESSIONsecretAUTHKEY",
        "user_id": str(ME),
        "peers": json.dumps({str(CHANNEL): CHANNEL_REF}),
    }
    assert_conforms(reader, sample)
    assert fake.count("get_messages") == 2 and fake.forbidden == []
    assert reader.account_key(Credentials(secrets=sample)) == f"user:{ME}"
    assert reader.identify(Credentials(secrets=sample)).name == "reader_account"
    # Without a session it reads nothing and says why, without a network call.
    asked = len(fake.calls)
    with pytest.raises(ReaderError) as caught:
        reader.read(Credentials(secrets={"api_id": API_ID, "api_hash": API_HASH}), "")
    assert caught.value.kind == "unauthorized" and len(fake.calls) == asked
    assert registry.get("user_account").descriptor.enabled_by == "telegram_user_reader_enabled"


# ------------------------------------------------------------------ chats: on request, linked only


def test_the_chat_list_is_groups_and_channels_only_and_is_not_stored(
    client, auth_headers, acct, db, now
):
    loaded = client.post(f"{TG}/chats/load", headers=auth_headers)
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["items"] == [
        {"chat_id": CHANNEL, "title": "Paid signals", "kind": "channel", "linked": False},
        {"chat_id": GROUP, "title": "Friends room", "kind": "group", "linked": False},
        {"chat_id": STRANGER, "title": "Other channel", "kind": "channel", "linked": False},
    ]
    assert "Alice" not in loaded.text and "777000999" not in loaded.text  # no person, no hash
    assert _count(db, TelegramChat) == 0 and "peers" not in _stored(db)
    assert acct.world.calls[-2][0] == "get_dialogs" and acct.world.calls[-2][2] == {"limit": 200}
    # Asked again at once: refused by the app's own spacing, Telegram is not asked.
    asked = len(acct.world.calls)
    again = client.post(f"{TG}/chats/load", headers=auth_headers)
    assert again.status_code == 429 and len(acct.world.calls) == asked
    assert client.get(f"{TG}/chats", headers=auth_headers).json() == {"items": []}


def test_only_linked_and_enabled_chats_are_ever_read(client, auth_headers, acct, db):
    acct.post(CHANNEL_REF, 1, "good morning")
    acct.post(GROUP_REF, 1, "sell")
    acct.post(STRANGER_REF, 1, "sell")

    # Nothing linked: Telegram is not contacted by a read at all.
    asked = len(acct.world.calls)
    assert acct.poll() == {"read": 0, "outcomes": {}}
    assert len(acct.world.calls) == asked

    refused = _link(client, auth_headers, acct.dep_id, chat=-1009999999999)
    assert refused.status_code == 422 and _count(db, TelegramLink) == 0
    acct.now["now"] += timedelta(seconds=10)
    made = _link(client, auth_headers, acct.dep_id, chat=CHANNEL)
    assert made.status_code == 201, made.text
    assert made.json()["chat_title"] == "Paid signals"
    assert json.loads(_stored(db)["peers"]) == {str(CHANNEL): CHANNEL_REF}  # the linked chat only
    assert "777000999" not in made.text

    acct.post(CHANNEL_REF, 2, "buy now")
    assert acct.poll() == {"read": 2, "outcomes": {"no_match": 1, "signal": 1}}
    read = [args[0] for name, args, _ in acct.world.calls if name == "get_messages"]
    assert read == [CHANNEL_REF]  # never the group, never the other channel
    assert [kw for name, _, kw in acct.world.calls if name == "get_messages"] == [{"limit": 20}]
    assert _count(db, ExternalSignal) == 1
    assert _row_of(db).cursor.isdigit()
    chats = client.get(f"{TG}/chats", headers=auth_headers).json()["items"]
    assert [(c["chat_id"], c["title"]) for c in chats] == [(CHANNEL, "Paid signals")]

    # The same messages come back on the next read and give nothing new.
    assert acct.poll()["outcomes"] == {}
    assert _count(db, ExternalSignal) == 1
    assert len(_log(client, auth_headers, made.json()["id"])) == 2

    # A link that is switched off is not read: no request is made for it.
    path = f"{TG}/links/{made.json()['id']}"
    assert client.patch(path, json={"enabled": False}, headers=auth_headers).status_code == 200
    acct.post(CHANNEL_REF, 3, "sell")
    asked = len(acct.world.calls)
    acct.poll()
    assert len(acct.world.calls) == asked and _count(db, ExternalSignal) == 1

    # Deleting the last link of a chat forgets how to read it.
    assert client.delete(path, headers=auth_headers).status_code == 204
    assert json.loads(_stored(db)["peers"]) == {}
    assert acct.world.forbidden == [] and set(acct.world.names()) <= ALLOWED_CALLS


def test_reads_are_spaced_bounded_and_never_fire_in_a_burst(
    client, auth_headers, acct, linked, db
):
    for n in range(1, 41):  # 40 fresh messages: only the newest 20 are asked for
        acct.post(CHANNEL_REF, n, "hello")
    first = acct.poll()
    assert first["read"] == 20
    asked = len(acct.world.calls)
    assert acct.poll(5) == {"skipped": "waiting for the next read"}  # not before 30 seconds
    assert len(acct.world.calls) == asked

    # The reader was away for an hour: old messages are not returned, a 5-minute-old one is
    # logged stale, and neither becomes a signal.
    acct.now["now"] += timedelta(hours=1)
    acct.post(CHANNEL_REF, 100, "buy", ago=3000)
    acct.post(CHANNEL_REF, 101, "buy", ago=300)
    assert acct.poll() == {"read": 1, "outcomes": {"stale": 1}}
    assert _count(db, ExternalSignal) == 0

    # An edit is a new version of the message; a hidden edit (a reaction) is not an edit.
    edited_at = acct.now["now"] - timedelta(seconds=2)
    acct.post(CHANNEL_REF, 102, "buy", ago=20, edit_date=edited_at)
    acct.post(CHANNEL_REF, 103, "sell", ago=4, edit_date=edited_at, edit_hide=True)
    assert acct.poll(30)["outcomes"] == {"edited_skipped": 1, "signal": 1}
    log = _log(client, auth_headers, linked)
    assert {(row["message_id"], row["edited"]) for row in log[:2]} == {(102, True), (103, False)}


def test_a_chat_the_account_can_no_longer_read_switches_its_link_off(
    client, auth_headers, acct, linked, db
):
    acct.world.fail("get_messages", ChannelPrivateError("left or removed"))
    assert acct.poll() == {"read": 0, "outcomes": {}}
    link = client.get(f"{TG}/links/{linked}", headers=auth_headers).json()
    assert link["enabled"] is False and "no longer lets" in link["status_note"]
    assert _row_of(db).state == "ok"


# ------------------------------------------------------------------ flood wait, revoked session


def test_a_flood_wait_is_respected_in_full_and_never_retried_early(
    client, auth_headers, acct, linked, db
):
    acct.post(CHANNEL_REF, 1, "buy")
    acct.world.fail("get_messages", FloodWaitError(3000))  # far above the bot reader's cap
    assert acct.poll() == {"error": "rate_limited"}
    told = acct.now["now"]
    row = _row_of(db)
    assert as_utc(row.retry_at) == told + timedelta(seconds=3000)
    assert row.last_error == "Telegram asked this account to wait before the next request"

    asked = len(acct.world.calls)
    assert acct.poll(60) == {"skipped": "waiting to retry"}
    assert acct.poll(2900) == {"skipped": "waiting to retry"}
    checked = client.post(f"{TG}/connection/check", headers=auth_headers).json()
    assert checked["ok"] is False and "wait" in checked["message"]
    listed = client.post(f"{TG}/chats/load", headers=auth_headers)
    assert listed.status_code == 429 and listed.json()["error"]["code"] == "TELEGRAM_WAIT"
    again = _start(client, auth_headers)  # logging in again is no way around the wait
    assert again.status_code == 429 and again.json()["error"]["details"]["retry_after_seconds"] > 0
    assert len(acct.world.calls) == asked  # not one request inside the wait
    assert _count(db, ExternalSignal) == 0

    acct.post(CHANNEL_REF, 2, "buy")
    assert acct.poll(41)["outcomes"] == {"signal": 1}  # after the wait; the old message is gone
    assert _row_of(db).retry_at is None

    # A wait with no number is long, not short.
    acct.world.fail("get_messages", FloodError("FLOOD"))
    acct.poll()
    assert as_utc(_row_of(db).retry_at) == acct.now["now"] + timedelta(seconds=300)


def test_a_revoked_session_stops_the_reader_until_the_user_logs_in_again(
    client, auth_headers, acct, linked, db
):
    old = _stored(db)["session"]
    acct.world.live.clear()  # the user ended the session in Telegram, or Telegram did
    acct.post(CHANNEL_REF, 1, "buy")
    assert acct.poll() == {"error": "unauthorized"}
    shown = client.get(f"{TG}/connection", headers=auth_headers).json()["connection"]
    assert shown["state"] == "unauthorized" and shown["retry_at"] is None
    assert shown["last_error"].startswith("Telegram no longer accepts the saved session")
    assert old not in json.dumps(shown)

    asked = len(acct.world.calls)
    assert acct.poll(3600) == {"skipped": "unauthorized"}
    assert client.post(f"{TG}/chats/load", headers=auth_headers).status_code == 422
    assert len(acct.world.calls) == asked and _count(db, ExternalSignal) == 0

    acct.now["now"] += timedelta(seconds=61)
    again = _login(client, auth_headers)
    assert again["state"] == "ok"
    stored = _stored(db)
    assert stored["session"] != old and json.loads(stored["peers"]) == {str(CHANNEL): CHANNEL_REF}
    acct.post(CHANNEL_REF, 2, "buy")
    assert acct.poll()["outcomes"] == {"signal": 1}  # the links were kept


def test_one_session_per_connection_and_deleting_ends_it(client, auth_headers, acct, linked, db):
    first = _stored(db)["session"]
    acct.now["now"] += timedelta(seconds=61)
    _login(client, auth_headers)
    second = _stored(db)["session"]
    assert first != second and acct.world.logged_out == [first]  # the old one is ended
    assert acct.world.live == {second} and _count(db, TelegramConnection) == 1

    assert client.delete(f"{TG}/connection", headers=auth_headers).status_code == 204
    assert acct.world.logged_out == [first, second] and acct.world.live == set()
    assert _count(db, TelegramConnection) == 0 and _count(db, TelegramLink) == 0
    assert acct.world.forbidden == [] and set(acct.world.names()) <= ALLOWED_CALLS


# ------------------------------------------------------------------ another user


def test_another_user_is_isolated(client, auth_headers, acct, linked, db, user):
    other = _other_user(db)
    acct.now["now"] += timedelta(seconds=61)
    assert _start(client, auth_headers).status_code == 200  # the first user has a login waiting
    waiting = client.get(f"{TG}/login", headers=other).json()
    assert waiting["pending"] is False and waiting["step"] is None
    asked = acct.world.count("sign_in")
    assert _code(client, other).status_code == 422  # cannot finish someone else's login
    assert acct.world.count("sign_in") == asked
    assert client.delete(f"{TG}/login", headers=other).status_code == 204
    assert user.id in user_login._pending  # and cannot cancel it
    assert client.post(f"{TG}/chats/load", headers=other).status_code == 404
    assert client.get(f"{TG}/connection", headers=other).json() == {"connection": None}
    assert client.get(f"{TG}/links/{linked}", headers=other).status_code == 404

    # The same Telegram account cannot feed a second user, and that login leaves no session.
    mine = _stored(db)["session"]
    assert _start(client, other).status_code == 200
    clash = _code(client, other)
    assert clash.status_code == 422 and "already connected" in clash.json()["error"]["message"]
    assert _count(db, TelegramConnection) == 1 and _stored(db)["session"] == mine
    assert len(acct.world.logged_out) == 1 and acct.world.logged_out[0] != mine
    assert mine in acct.world.live

    # Another account for the other user: its reads never reach the first user's link.
    acct.world.user_id = 777
    acct.now["now"] += timedelta(seconds=61)
    assert _start(client, other).status_code == 200
    assert _code(client, other).json()["step"] == "done"
    assert _count(db, TelegramConnection) == 2
    assert _link(client, other, acct.dep_id, chat=CHANNEL).status_code == 404
    acct.post(CHANNEL_REF, 1, "buy")
    acct.now["now"] += timedelta(seconds=30)
    before = acct.world.count("get_messages")
    summary = service.poll_connection(
        db, _row_of(db), registry.get("user_account"), acct.now["now"], timedelta(seconds=120)
    )
    assert summary["outcomes"] == {"signal": 1}
    assert acct.world.count("get_messages") - before == 1 and _count(db, ExternalSignal) == 1


def test_the_bot_reader_keeps_its_own_wait_cap_and_needs_no_login(client, auth_headers, db):
    assert registry.get("bot_api").descriptor.interactive_login is False
    assert registry.get("bot_api").descriptor.full_flood_wait is False
    assert service.min_poll_seconds(registry.get("bot_api").descriptor) == 0
    assert service.min_poll_seconds(user_account.DESCRIPTOR) == 30
