"""The contract every Telegram reader fulfils (D107, docs/27 section 1).

A reader only fetches messages. It never logs in for the user, never stores anything, and never
decides what a message means: parsing and signal intake live in `parser` and `service`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from app.brokers.contract import BrokerCredentials, FieldSpec

Credentials = BrokerCredentials  # the same encrypted secrets + plain config pair
ErrorKind = Literal["unauthorized", "conflict", "rate_limited", "unavailable"]


@dataclass(frozen=True)
class ReaderDescriptor:
    id: str
    name: str
    fields: tuple[FieldSpec, ...]
    reads: str  # one sentence: which chats this reader can see
    interactive_login: bool = False  # the user must type a login code themselves
    docs_url: str = ""
    notes: str = ""
    # Cautions for a reader that works with the user's own account (D110). All off for a bot.
    linked_chats_only: bool = False  # it is handed the linked chats and reads nothing else
    max_linked_chats: int = 0  # how many different chats one connection may link, 0 = no limit
    min_poll_seconds: int = 0  # the least time between two reads of one connection
    full_flood_wait: bool = False  # a wait Telegram names is kept in full, never shortened
    enabled_by: str = ""  # name of a boolean setting that must be on, "" = always offered
    warning: str = ""  # shown to the user before they connect

    def field_names(self, *, secret: bool) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.secret is secret)

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "secret": f.secret,
                    "required": f.required,
                    "help": f.help,
                }
                for f in self.fields
            ],
            "reads": self.reads,
            "interactive_login": self.interactive_login,
            "docs_url": self.docs_url,
            "notes": self.notes,
            "linked_chats_only": self.linked_chats_only,
            "max_linked_chats": self.max_linked_chats,
            "min_poll_seconds": self.min_poll_seconds,
            "warning": self.warning,
        }


@dataclass(frozen=True)
class IncomingMessage:
    """One message as read. Everything in it is untrusted outside text or numbers."""

    chat_id: int
    message_id: int
    text: str
    # Telegram's own send time (edit time for an edit), UTC. Used only to drop old messages.
    sent_at: datetime | None = None
    edited: bool = False
    edit_version: int = 0  # 0 for the original; tells two edits of one message apart
    forwarded: bool = False
    chat_title: str = ""
    chat_kind: str = ""  # group | supergroup | channel | private


@dataclass(frozen=True)
class ReadResult:
    messages: tuple[IncomingMessage, ...]
    cursor: str  # opaque; stored by the service and handed back on the next read
    unreadable: tuple[int, ...] = ()  # linked chats Telegram no longer lets the account read


@dataclass(frozen=True)
class ChatInfo:
    """A chat the account can read, for the user to pick from. `ref` is what the reader needs
    to read it later; it is kept encrypted for linked chats only and never returned by an API."""

    chat_id: int
    title: str
    kind: str
    ref: str = field(default="", repr=False)


@dataclass(frozen=True)
class ReaderIdentity:
    account_key: str
    name: str


class ReaderError(Exception):
    """A reader could not read. The message is safe to log and to show: never a secret."""

    def __init__(self, kind: ErrorKind, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.retry_after = retry_after


class TelegramReader(Protocol):
    """Implementations hold no per-user state; credentials and the cursor are passed in."""

    descriptor: ReaderDescriptor

    def validate(self, credentials: Credentials) -> list[str]:
        """Problems with the supplied values, found without any network call."""
        ...

    def account_key(self, credentials: Credentials) -> str:
        """A non-secret id of the Telegram account behind the credentials. No network call."""
        ...

    def identify(self, credentials: Credentials) -> ReaderIdentity:
        """One call that proves the credentials work. Raises ReaderError."""
        ...

    def read(self, credentials: Credentials, cursor: str) -> ReadResult:
        """New messages since `cursor` ("" on the first read). Returns at once; never waits for
        messages. Raises ReaderError. The returned cursor never goes backwards."""
        ...


class AccountReader(TelegramReader, Protocol):
    """What a `linked_chats_only` reader adds: a chat list on request, and ending its session."""

    def list_chats(self, credentials: Credentials) -> tuple[ChatInfo, ...]:
        """Groups and channels of the account: ids, titles and kinds only. Raises ReaderError."""
        ...

    def end_session(self, credentials: Credentials) -> bool:
        """Ask Telegram to end the stored session. Never raises; False when it could not."""
        ...
