"""The live market-data contract (D92). The runner, the runtime and the API use only these
types, never a broker's own classes. Market data only: nothing here can place an order (D75).

A broker that offers Capability.LIVE_QUOTES implements `build_live(context) -> LiveStack`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from app.brokers.contract import BrokerCredentials, CheckResult
from app.core.config import Settings
from app.db.models import Instrument
from app.live.quotes import Quote, QuoteBook

FeedKey = tuple[str, str]  # (broker exchange code, broker instrument token)


@runtime_checkable
class BrokerSession(Protocol):
    """The broker login held in memory (D81). `status` must never include the token."""

    def current(self) -> Any | None: ...

    def clear(self) -> None: ...

    def status(self) -> dict[str, Any]: ...


@runtime_checkable
class LiveFeed(Protocol):
    """A streaming connection that writes normalized quotes into the shared QuoteBook."""

    state: str  # IDLE | NO_TOKEN | CONNECTING | CONNECTED | BACKOFF | TOKEN_EXPIRED | STOPPED
    last_message_at: datetime | None
    last_error: str

    def subscribe(self, keys: Iterable[FeedKey], *, depth: bool = False) -> None: ...

    def unsubscribe(self, keys: Iterable[FeedKey]) -> None: ...

    def subscription_count(self) -> int: ...

    def is_stale(self, now: datetime) -> bool: ...

    async def run(self, stop: asyncio.Event) -> None: ...


@dataclass(frozen=True)
class LiveContext:
    """What the runtime hands a broker when it builds the live stack."""

    settings: Settings
    quotes: QuoteBook
    clock: Callable[[], datetime]
    credentials: Callable[[], BrokerCredentials]  # read on every use, so edits apply at once
    on_quote: Callable[[Quote], None]  # called after each quote is stored


@dataclass
class LiveStack:
    """Everything the live runner needs from one broker, in broker-neutral terms."""

    broker_id: str
    sessions: BrokerSession
    feed: LiveFeed
    login_url: Callable[[], str | None]
    complete_login: Callable[[str], None]  # exchange the one-time code or accept a token
    pull_quote: Callable[[str, str, datetime], Quote | None]  # REST quote into the QuoteBook
    fetch_master: Callable[[], str]  # today's instrument master as text
    exchange_of: Callable[[Instrument], str]  # the broker's exchange code for an instrument
    ping: Callable[[], CheckResult]  # one read-only call proving the session works
    diagnostics: Callable[[str, str, datetime], dict[str, Any]]  # raw read-only sample
    index_tokens: Mapping[str, str] = field(default_factory=dict)  # underlying -> index token
    client: Any = None  # the broker's own client, for that broker's tests only


class LiveBuilder(Protocol):
    def build_live(self, context: LiveContext) -> LiveStack: ...
