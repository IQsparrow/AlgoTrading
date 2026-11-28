"""The only door to a Telegram user account (D110, docs/27 section 9).

Everything the app can ask Telegram to do with a user's own account is one of the seven methods
of `ReadOnlyTelegram`. The client library (Telethon) is reached only through `_Gate`, which
passes the calls named in `ALLOWED_CALLS` and refuses every other one, so no code in this app
can send a message, join or leave a chat, mark anything read, download media or read contacts:
those calls do not exist here. The one call that is not a read is `log_out`, which ends the
app's own session when the user removes or replaces the connection.

The library is imported inside `_library_client` and `_library_peer` only, so the app and the
tests run without it. Tests put a fake in place of both. An error from the library is turned
into a `ClientError` by its class name; its text is never kept, logged or shown, because it can
quote the request.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from app.telegram.contract import ChatInfo

T = TypeVar("T")

ALLOWED_CALLS = frozenset(
    {
        "connect",
        "disconnect",
        "send_code_request",  # asks Telegram to send the login code to the user's own app
        "sign_in",
        "get_me",
        "get_dialogs",
        "get_messages",
        "log_out",
    }
)
DEVICE_NAME = "Algo Platform signal reader"
CALL_TIMEOUT_SECONDS = 30.0
MAX_TEXT = 4096
MAX_TITLE = 120

ErrorKind = Literal[
    "flood_wait",
    "code_invalid",
    "code_expired",
    "password_invalid",
    "phone_invalid",
    "api_invalid",
    "unauthorized",
    "busy",
    "unavailable",
]

# Library error class names (any class in the error's ancestry counts), most specific first.
_ERRORS: tuple[tuple[ErrorKind, frozenset[str]], ...] = (
    ("flood_wait", frozenset({"FloodError", "PhonePasswordFloodError"})),
    ("code_invalid", frozenset({"PhoneCodeInvalidError", "PhoneCodeEmptyError"})),
    ("code_expired", frozenset({"PhoneCodeExpiredError"})),
    (
        "password_invalid",
        frozenset({"PasswordHashInvalidError", "PasswordEmptyError", "SrpIdInvalidError"}),
    ),
    (
        "phone_invalid",
        frozenset(
            {"PhoneNumberInvalidError", "PhoneNumberBannedError", "PhoneNumberUnoccupiedError"}
        ),
    ),
    ("api_invalid", frozenset({"ApiIdInvalidError", "ApiIdPublishedFloodError"})),
    ("unauthorized", frozenset({"UnauthorizedError", "AuthKeyError"})),
)
_PASSWORD_NEEDED = "SessionPasswordNeededError"
_CHAT_GONE = frozenset(
    {
        "ChannelPrivateError",
        "ChannelInvalidError",
        "ChannelBannedError",
        "ChatIdInvalidError",
        "ChatForbiddenError",
        "PeerIdInvalidError",
        "UserBannedInChannelError",
    }
)

_LOCK = threading.Lock()  # one conversation with Telegram at a time in this process


class ClientError(Exception):
    """Telegram refused or could not be reached. Holds a kind and numbers, never a secret."""

    def __init__(self, kind: ErrorKind, seconds: int | None = None, detail: str = "") -> None:
        super().__init__(kind)
        self.kind: ErrorKind = kind
        self.seconds = seconds
        self.detail = detail  # a class name at most


@dataclass(frozen=True)
class ApiKeys:
    api_id: int
    api_hash: str = field(repr=False)


@dataclass(frozen=True)
class CodeSent:
    session: str = field(repr=False)
    code_hash: str = field(repr=False)


@dataclass(frozen=True)
class PasswordNeeded:
    session: str = field(repr=False)


@dataclass(frozen=True)
class SignedIn:
    session: str = field(repr=False)
    user_id: int
    name: str


@dataclass(frozen=True)
class RawMessage:
    message_id: int
    text: str
    date: datetime
    edit_date: datetime | None = None
    forwarded: bool = False


class _Gate:
    """The library client with every call but the allowed ones removed."""

    __slots__ = ("__raw",)

    def __init__(self, raw: Any) -> None:
        self.__raw = raw

    def __getattr__(self, name: str) -> Any:
        if name not in ALLOWED_CALLS:
            raise AttributeError(f"the Telegram account reader may not use '{name}'")
        return getattr(self.__raw, name)

    def session_text(self) -> str:
        return str(self.__raw.session.save())


def _library_client(session: str, api_id: int, api_hash: str) -> Any:
    """A Telethon client that never sleeps on a flood wait by itself, never reconnects on its
    own and receives no pushed updates. Building it opens no connection."""
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    logging.getLogger("telethon").setLevel(logging.WARNING)
    return TelegramClient(
        StringSession(session or None),
        api_id,
        api_hash,
        timeout=10,
        request_retries=3,  # a move to the account's data centre counts as a retry
        connection_retries=1,
        auto_reconnect=False,
        flood_sleep_threshold=0,  # a flood wait is raised, and the service keeps the wait
        receive_updates=False,
        device_model=DEVICE_NAME,
        app_version="1",
    )


def parse_ref(ref: str) -> tuple[str, int, int]:
    """`c:<channel id>:<access hash>` or `g:<group id>` as (kind, id, access hash)."""
    parts = ref.split(":")
    if len(parts) == 3 and parts[0] == "c":
        return "c", int(parts[1]), int(parts[2])
    if len(parts) == 2 and parts[0] == "g":
        return "g", int(parts[1]), 0
    raise ValueError("unknown chat reference")


def _library_peer(ref: str) -> Any:
    from telethon.tl import types

    kind, peer_id, access_hash = parse_ref(ref)
    if kind == "c":
        return types.InputPeerChannel(peer_id, access_hash)
    return types.InputPeerChat(peer_id)


def _names(exc: BaseException) -> set[str]:
    return {cls.__name__ for cls in type(exc).__mro__}


def _translate(exc: BaseException) -> ClientError:
    names = _names(exc)
    for kind, group in _ERRORS:
        if names & group:
            seconds = getattr(exc, "seconds", None)
            wait = seconds if isinstance(seconds, int) and seconds > 0 else None
            return ClientError(kind, wait if kind == "flood_wait" else None)
    return ClientError("unavailable", detail=type(exc).__name__)


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _message(row: Any) -> RawMessage | None:
    message_id, date = getattr(row, "id", None), _utc(getattr(row, "date", None))
    if not isinstance(message_id, int) or isinstance(message_id, bool) or date is None:
        return None
    text = getattr(row, "message", None)  # a caption is also here; media is never fetched
    edited = None if getattr(row, "edit_hide", False) else _utc(getattr(row, "edit_date", None))
    return RawMessage(
        message_id=message_id,
        text=text[:MAX_TEXT] if isinstance(text, str) else "",
        date=date,
        edit_date=edited,
        forwarded=getattr(row, "fwd_from", None) is not None,
    )


def _chat(dialog: Any) -> ChatInfo | None:
    """A group or a channel as id, title, kind and reference. A private chat is a person, so
    it is never listed: the reader does not collect the user's contacts."""
    if getattr(dialog, "is_user", True):
        return None
    entity, chat_id = getattr(dialog, "entity", None), getattr(dialog, "id", None)
    peer_id = getattr(entity, "id", None)
    if not isinstance(chat_id, int) or not isinstance(peer_id, int):
        return None
    title = str(getattr(dialog, "name", "") or "")[:MAX_TITLE]
    if getattr(dialog, "is_channel", False):
        access_hash = getattr(entity, "access_hash", None)
        if not isinstance(access_hash, int):
            return None
        kind = "channel" if getattr(entity, "broadcast", False) else "supergroup"
        return ChatInfo(chat_id, title, kind, f"c:{peer_id}:{access_hash}")
    if getattr(dialog, "is_group", False):
        return ChatInfo(chat_id, title, "group", f"g:{peer_id}")
    return None


def _display_name(me: Any) -> str:
    return str(getattr(me, "username", None) or getattr(me, "first_name", None) or "")[:64]


@dataclass
class ReadOnlyTelegram:
    """Each method opens one connection, does its one job and closes. Nothing is kept."""

    make_raw: Callable[[str, int, str], Any] = _library_client
    make_peer: Callable[[str], Any] = _library_peer
    pause: float = 0.3  # seconds between the history requests of two chats
    timeout: float = CALL_TIMEOUT_SECONDS

    def _run(self, keys: ApiKeys, session: str, work: Callable[[_Gate], Awaitable[T]]) -> T:
        async def scoped() -> T:
            gate = _Gate(self.make_raw(session, keys.api_id, keys.api_hash))
            try:
                await gate.connect()
                return await work(gate)
            finally:
                try:
                    closing = gate.disconnect()
                    if inspect.isawaitable(closing):
                        await closing
                except Exception:  # closing is best effort; the result or error stands
                    pass

        if not _LOCK.acquire(timeout=self.timeout):
            raise ClientError("busy")
        try:
            return asyncio.run(asyncio.wait_for(scoped(), self.timeout))
        except ClientError:
            raise
        except Exception as exc:  # the library's text can quote the request: class name only
            raise _translate(exc) from None
        finally:
            _LOCK.release()

    # ---- login: every value is typed by the user and passed straight through

    def request_code(self, keys: ApiKeys, phone: str) -> CodeSent:
        """Ask Telegram to send a login code to the user's Telegram app. The app never sees
        the code unless the user types it."""

        async def work(gate: _Gate) -> CodeSent:
            sent = await gate.send_code_request(phone)
            return CodeSent(gate.session_text(), str(sent.phone_code_hash))

        return self._run(keys, "", work)

    def submit_code(
        self, keys: ApiKeys, session: str, phone: str, code: str, code_hash: str
    ) -> SignedIn | PasswordNeeded:
        async def work(gate: _Gate) -> SignedIn | PasswordNeeded:
            try:
                me = await gate.sign_in(phone, code, phone_code_hash=code_hash)
            except Exception as exc:
                if _PASSWORD_NEEDED in _names(exc):
                    return PasswordNeeded(gate.session_text())
                raise
            return SignedIn(gate.session_text(), int(me.id), _display_name(me))

        return self._run(keys, session, work)

    def submit_password(self, keys: ApiKeys, session: str, password: str) -> SignedIn:
        """The two-step password goes to the library for this one call and is not kept."""

        async def work(gate: _Gate) -> SignedIn:
            me = await gate.sign_in(password=password)
            return SignedIn(gate.session_text(), int(me.id), _display_name(me))

        return self._run(keys, session, work)

    # ---- reading

    def who(self, keys: ApiKeys, session: str) -> SignedIn:
        async def work(gate: _Gate) -> SignedIn:
            me = await gate.get_me()
            if me is None:  # the library answers None for a session Telegram no longer knows
                raise ClientError("unauthorized")
            return SignedIn(session, int(me.id), _display_name(me))

        return self._run(keys, session, work)

    def chats(self, keys: ApiKeys, session: str, limit: int) -> tuple[ChatInfo, ...]:
        """Groups and channels of the account, newest first. Only called when the user asks."""

        async def work(gate: _Gate) -> tuple[ChatInfo, ...]:
            dialogs = await gate.get_dialogs(limit=limit)
            found = (_chat(dialog) for dialog in dialogs)
            return tuple(chat for chat in found if chat is not None)

        return self._run(keys, session, work)

    def history(
        self, keys: ApiKeys, session: str, refs: Mapping[int, str], limit: int
    ) -> tuple[dict[int, tuple[RawMessage, ...]], tuple[int, ...]]:
        """The newest `limit` messages of each given chat, and the chats that could not be
        read. Reading the history does not mark anything read."""

        async def work(gate: _Gate) -> tuple[dict[int, tuple[RawMessage, ...]], tuple[int, ...]]:
            found: dict[int, tuple[RawMessage, ...]] = {}
            gone: list[int] = []
            for position, (chat_id, ref) in enumerate(refs.items()):
                if position and self.pause > 0:
                    await asyncio.sleep(self.pause)
                try:
                    peer = self.make_peer(ref)
                except ValueError:
                    gone.append(chat_id)
                    continue
                try:
                    rows = await gate.get_messages(peer, limit=limit)
                except Exception as exc:
                    if _names(exc) & _CHAT_GONE:
                        gone.append(chat_id)
                        continue
                    raise
                messages = (_message(row) for row in rows or ())
                found[chat_id] = tuple(m for m in messages if m is not None)
            return found, tuple(gone)

        return self._run(keys, session, work)

    # ---- the one call that is not a read

    def end_session(self, keys: ApiKeys, session: str) -> bool:
        """Log this app's own session out of the account. False when Telegram did not confirm."""

        async def work(gate: _Gate) -> bool:
            return bool(await gate.log_out())

        try:
            return self._run(keys, session, work)
        except ClientError:
            return False
