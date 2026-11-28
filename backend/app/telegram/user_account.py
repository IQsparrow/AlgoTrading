"""User-account Telegram reader (D110, docs/27 section 9): reads the linked chats of the user's
own Telegram account, including channels the user only follows.

It fulfils the same contract as the bot reader and holds no per-user state. It reads only the
chats handed to it in the credentials (the service passes the chats of enabled links and no
others), a fixed number of the newest messages of each, and nothing older than a short
look-back. The login lives in `user_login`; this class has no login call.

The cursor is the Telegram time (seconds) of the newest message read. Messages are picked by
time, so an overlap of one second is read again and dropped by the service's own de-duplication.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.brokers.contract import FieldSpec
from app.core.time import now_utc
from app.telegram import registry
from app.telegram.contract import (
    ChatInfo,
    Credentials,
    IncomingMessage,
    ReaderDescriptor,
    ReaderError,
    ReaderIdentity,
    ReadResult,
)
from app.telegram.user_client import ApiKeys, ClientError, ReadOnlyTelegram

READER_ID = "user_account"
PEERS = "peers"  # in the encrypted values: JSON of chat id -> reference, linked chats only

MAX_LINKED_CHATS = 10  # chats read per connection
MESSAGES_PER_CHAT = 20  # newest messages asked for per chat and read
LOOKBACK_SECONDS = 600  # nothing older than this is returned, whatever the cursor says
MIN_POLL_SECONDS = 30  # least time between two reads of one account
CHAT_LIST_LIMIT = 200  # newest conversations looked at when the user asks for the list
UNKNOWN_WAIT_SECONDS = 300  # when Telegram says "wait" without a number

WARNING = (
    "This logs the app in as your own Telegram account and stores the session (encrypted). "
    "The session gives access to your whole account: every chat, not only the ones you link. "
    "Automated reading with a personal account may breach Telegram's terms of service and can "
    "get the account limited or banned. Reading or acting on someone else's paid signal channel "
    "may breach that channel's terms. Use the bot reader where it is enough, and use a separate "
    "Telegram account for this one, not your main account."
)

DESCRIPTOR = ReaderDescriptor(
    id=READER_ID,
    name="Telegram account (your own login)",
    fields=(
        FieldSpec("api_id", "API id", secret=True, help="A number from my.telegram.org."),
        FieldSpec("api_hash", "API hash", secret=True, help="32 characters from my.telegram.org."),
        FieldSpec(
            "phone",
            "Phone number",
            secret=True,
            help="With the country code, for example +91... Used for the login and not kept.",
        ),
    ),
    reads=(
        "Groups and channels your Telegram account can read, including channels you only "
        "follow. Only the chats you link are read."
    ),
    interactive_login=True,
    docs_url="https://my.telegram.org",
    notes=(
        "You log in yourself: Telegram sends a code to your Telegram app and you type it here, "
        "then your two-step password if you have one. The app reads at most "
        f"{MESSAGES_PER_CHAT} new messages per linked chat every {MIN_POLL_SECONDS} seconds, "
        f"from at most {MAX_LINKED_CHATS} chats. It never sends, joins, leaves or marks read."
    ),
    linked_chats_only=True,
    max_linked_chats=MAX_LINKED_CHATS,
    min_poll_seconds=MIN_POLL_SECONDS,
    full_flood_wait=True,
    enabled_by="telegram_user_reader_enabled",
    warning=WARNING,
)


def chat_refs(credentials: Credentials) -> dict[int, str]:
    """The chats the reader was handed: chat id -> reference. Empty when none or unreadable."""
    try:
        raw = json.loads(credentials.get(PEERS) or "{}")
        return {int(key): str(value) for key, value in raw.items()}
    except (ValueError, AttributeError):
        return {}


def reader_error(error: ClientError) -> ReaderError:
    """A client refusal as the contract's error. The text is fixed: it never holds a value."""
    if error.kind == "flood_wait":
        return ReaderError(
            "rate_limited",
            "Telegram asked this account to wait before the next request",
            error.seconds or UNKNOWN_WAIT_SECONDS,
        )
    if error.kind == "unauthorized":
        return ReaderError(
            "unauthorized",
            "Telegram no longer accepts the saved session (logged out, revoked, or the account "
            "is restricted). Log in again.",
        )
    if error.kind == "api_invalid":
        return ReaderError("unauthorized", "Telegram refused the API id and hash. Log in again.")
    if error.kind == "busy":
        return ReaderError("unavailable", "Another Telegram request is still running")
    return ReaderError("unavailable", f"Telegram unreachable ({error.detail or error.kind})")


def _keys(credentials: Credentials) -> tuple[ApiKeys, str]:
    api_id, session = credentials.get("api_id"), credentials.get("session")
    if not api_id.isdigit() or not credentials.get("api_hash") or not session:
        raise ReaderError("unauthorized", "No Telegram session is saved. Log in again.")
    return ApiKeys(int(api_id), credentials.get("api_hash")), session


@dataclass
class UserAccountReader:
    client: ReadOnlyTelegram = field(default_factory=ReadOnlyTelegram)
    clock: Callable[[], datetime] = now_utc
    descriptor: ReaderDescriptor = DESCRIPTOR

    def validate(self, credentials: Credentials) -> list[str]:
        problems = []
        if not credentials.get("api_id").isdigit():
            problems.append("API id is required and is a number")
        if not credentials.get("api_hash"):
            problems.append("API hash is required")
        if not credentials.get("session") or not credentials.get("user_id").isdigit():
            problems.append("No session is saved: log in with the login steps")
        return problems

    def account_key(self, credentials: Credentials) -> str:
        return "user:" + credentials.get("user_id")

    def identify(self, credentials: Credentials) -> ReaderIdentity:
        keys, session = _keys(credentials)
        try:
            me = self.client.who(keys, session)
        except ClientError as exc:
            raise reader_error(exc) from None
        if str(me.user_id) != credentials.get("user_id"):
            raise ReaderError("unauthorized", "The saved session is for another Telegram account")
        return ReaderIdentity(self.account_key(credentials), me.name)

    def read(self, credentials: Credentials, cursor: str) -> ReadResult:
        keys, session = _keys(credentials)
        previous = int(cursor) if cursor.isdigit() else 0
        floor = max(previous, int(self.clock().timestamp()) - LOOKBACK_SECONDS)
        refs = dict(sorted(chat_refs(credentials).items())[:MAX_LINKED_CHATS])
        if not refs:  # no linked chat: Telegram is not contacted at all
            return ReadResult((), str(previous) if previous else "")
        try:
            found, gone = self.client.history(keys, session, refs, MESSAGES_PER_CHAT)
        except ClientError as exc:
            raise reader_error(exc) from None
        messages: list[IncomingMessage] = []
        for chat_id, rows in found.items():
            if chat_id not in refs:  # never pass on a chat that was not asked for
                continue
            for row in rows[:MESSAGES_PER_CHAT]:
                stamp = row.edit_date or row.date
                if int(stamp.timestamp()) < floor:
                    continue
                edited = row.edit_date is not None
                messages.append(
                    IncomingMessage(
                        chat_id=chat_id,
                        message_id=row.message_id,
                        text=row.text,
                        sent_at=stamp,
                        edited=edited,
                        edit_version=int(stamp.timestamp()) if edited else 0,
                        forwarded=row.forwarded,
                    )
                )
        messages.sort(key=lambda m: (m.edit_version or _seconds(m), m.chat_id, m.message_id))
        newest = max((_seconds(m) for m in messages), default=0)
        position = max(previous, newest)
        return ReadResult(
            tuple(messages),
            str(position) if position else "",
            tuple(chat_id for chat_id in gone if chat_id in refs),
        )

    def list_chats(self, credentials: Credentials) -> tuple[ChatInfo, ...]:
        keys, session = _keys(credentials)
        try:
            return self.client.chats(keys, session, CHAT_LIST_LIMIT)
        except ClientError as exc:
            raise reader_error(exc) from None

    def end_session(self, credentials: Credentials) -> bool:
        try:
            keys, session = _keys(credentials)
        except ReaderError:
            return False
        return self.client.end_session(keys, session)


def _seconds(message: IncomingMessage) -> int:
    return 0 if message.sent_at is None else int(message.sent_at.timestamp())


registry.register(UserAccountReader())
