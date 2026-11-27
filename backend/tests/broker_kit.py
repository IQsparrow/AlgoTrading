"""Conformance kit for broker integrations (D92) and a minimal example broker.

`assert_conforms(integration, sample)` is the bar every integration must clear. `ExampleBroker`
is the smallest integration that clears it: copy its shape when adding a real broker
(docs/24_ADDING_A_BROKER.md). It talks to no network.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.brokers.contract import (
    BrokerCredentials,
    BrokerDescriptor,
    BrokerIntegration,
    Capability,
    CheckResult,
    FieldSpec,
    bad_choices,
    missing_required,
)
from app.brokers.live import BrokerSession, LiveContext, LiveFeed, LiveStack
from app.core.config import Settings
from app.db.models import Instrument
from app.live.quotes import Quote, QuoteBook

ORDER_WORDS = re.compile(r"place|modify|cancel|order|basket|gtt|oco|convert|margin", re.IGNORECASE)
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
NOW = datetime(2026, 11, 27, 4, 0, tzinfo=UTC)


def _public(obj: object) -> list[str]:
    return [name for name in dir(obj) if not name.startswith("_")]


def split_sample(descriptor: BrokerDescriptor, sample: dict[str, str]) -> BrokerCredentials:
    secret_names = set(descriptor.field_names(secret=True))
    return BrokerCredentials(
        secrets={k: v for k, v in sample.items() if k in secret_names},
        config={k: v for k, v in sample.items() if k not in secret_names},
    )


def assert_conforms(integration: BrokerIntegration, sample: dict[str, str]) -> None:
    """`sample` maps every required field to a made-up value. Nothing here uses the network."""
    d = integration.descriptor
    assert ID_PATTERN.match(d.id), "id must be a short lowercase slug"
    assert d.name.strip(), "name is required"
    assert d.auth in ("redirect", "token")
    names = [f.name for f in d.fields]
    assert len(names) == len(set(names)), "field names must be unique"
    assert d.field_names(secret=True), "at least one secret field (the key or token)"
    assert all(not (f.secret and f.choices) for f in d.fields), "a secret cannot be a choice"

    # Market data only (D75).
    assert [n for n in _public(integration) if ORDER_WORDS.search(n)] == []
    assert [c.value for c in d.capabilities if ORDER_WORDS.search(c.value)] == []

    # Validation needs no network and names what is missing.
    problems = integration.validate(BrokerCredentials())
    required = [f for f in d.fields if f.required]
    assert len(problems) >= len(required)
    for spec in required:
        assert any(spec.label in problem for problem in problems), f"{spec.label} not reported"
    credentials = split_sample(d, sample)
    assert integration.validate(credentials) == []

    # Login address follows the auth kind.
    url = integration.login_url(credentials)
    if d.auth == "redirect":
        assert url is not None and url.startswith(("http://", "https://"))
        assert integration.login_url(BrokerCredentials()) is None
    else:
        assert url is None

    # Nothing secret leaks through the public description or a repr.
    public = json.dumps(d.to_public())
    assert json.loads(public)["orders"] is False
    for name in d.field_names(secret=True):
        assert sample[name] not in public
        assert sample[name] not in repr(credentials)

    if Capability.LIVE_QUOTES in d.capabilities:
        _assert_live_conforms(integration, credentials)
    else:
        assert not hasattr(integration, "build_live")


def _assert_live_conforms(integration: Any, credentials: BrokerCredentials) -> None:
    applied: list[Quote] = []
    stack: LiveStack = integration.build_live(
        LiveContext(
            settings=Settings(_env_file=None),
            quotes=QuoteBook(),
            clock=lambda: NOW,
            credentials=lambda: credentials,
            on_quote=applied.append,
        )
    )
    assert stack.broker_id == integration.descriptor.id
    assert isinstance(stack.sessions, BrokerSession)
    assert isinstance(stack.feed, LiveFeed)
    assert [n for n in _public(stack.feed) if ORDER_WORDS.search(n)] == []

    # Logged out: no session, a status that says so, and a feed that counts as stale.
    assert stack.sessions.current() is None
    status = stack.sessions.status()
    assert status["connected"] is False
    assert stack.feed.is_stale(NOW) is True

    # Subscriptions are counted and can be removed.
    before = stack.feed.subscription_count()
    stack.feed.subscribe([("X", "1"), ("X", "2")])
    stack.feed.subscribe([("X", "1")])  # repeating a key adds nothing
    assert stack.feed.subscription_count() == before + 2
    stack.feed.unsubscribe([("X", "1"), ("X", "2")])
    assert stack.feed.subscription_count() == before

    # The broker names its own exchange code for an instrument.
    future = Instrument(symbol="F", exchange="NSE", segment="FUT", name="f", instrument_token="1")
    assert stack.exchange_of(future).strip()

    # A check without a session makes no claim that the broker answered.
    assert stack.ping().live is False


# --------------------------------------------------------------------------- example broker


class ExampleSession:
    def __init__(self) -> None:
        self._token = ""

    def store(self, token: str) -> None:
        self._token = token

    def current(self) -> str | None:
        return self._token or None

    def clear(self) -> None:
        self._token = ""

    def status(self) -> dict[str, Any]:
        return {"connected": bool(self._token), "issued_at": None, "expires_at": None}


class ExampleFeed:
    """Keeps subscriptions and stores whole normalized quotes with `QuoteBook.put`."""

    def __init__(self, context: LiveContext, sessions: ExampleSession) -> None:
        self._context = context
        self._sessions = sessions
        self._keys: set[tuple[str, str]] = set()
        self.state = "IDLE"
        self.last_message_at: datetime | None = None
        self.last_error = ""

    def subscribe(self, keys: Iterable[tuple[str, str]], *, depth: bool = False) -> None:
        del depth
        self._keys.update(keys)

    def unsubscribe(self, keys: Iterable[tuple[str, str]]) -> None:
        self._keys.difference_update(keys)

    def subscription_count(self) -> int:
        return len(self._keys)

    def is_stale(self, now: datetime) -> bool:
        if self.state != "CONNECTED" or self.last_message_at is None:
            return True
        return (now - self.last_message_at).total_seconds() > 10

    async def run(self, stop: asyncio.Event) -> None:
        self.state = "CONNECTED" if self._sessions.current() else "NO_TOKEN"
        await stop.wait()
        self.state = "STOPPED"

    def push(self, exchange: str, token: str, ltp: str, now: datetime) -> None:
        """Test hook: a tick arrives. Ignored unless the key is subscribed."""
        if (exchange, token) not in self._keys:
            return
        self.state = "CONNECTED"
        self.last_message_at = now
        price = Decimal(ltp)
        quote = Quote(exchange, token, now, ltp=price, bid=price, ask=price, volume=Decimal(1))
        self._context.quotes.put(quote)
        self._context.on_quote(quote)


EXAMPLE = BrokerDescriptor(
    id="example",
    name="Example broker",
    auth="token",
    capabilities=frozenset({Capability.LIVE_QUOTES, Capability.QUOTE_SNAPSHOT}),
    fields=(
        FieldSpec("access_token", "Access token", secret=True),
        FieldSpec("client_id", "Client ID"),
        FieldSpec("region", "Region", required=False, choices=("in", "sg")),
    ),
    notes="Test-only broker used by the conformance kit.",
)


class ExampleBroker:
    descriptor = EXAMPLE

    def __init__(self) -> None:
        self.stacks: list[LiveStack] = []

    def validate(self, credentials: BrokerCredentials) -> list[str]:
        return missing_required(EXAMPLE, credentials) + bad_choices(EXAMPLE, credentials)

    def login_url(self, credentials: BrokerCredentials) -> str | None:
        del credentials
        return None  # token auth: there is no browser step

    def check(self, credentials: BrokerCredentials) -> CheckResult:
        problems = self.validate(credentials)
        return CheckResult(ok=not problems, message="; ".join(problems) or "Values look complete.")

    def build_live(self, context: LiveContext) -> LiveStack:
        sessions = ExampleSession()
        feed = ExampleFeed(context, sessions)

        def pull_quote(exchange: str, token: str, now: datetime) -> Quote | None:
            quote = Quote(exchange, token, now, ltp=Decimal("42"), bid=Decimal("41.9"))
            context.quotes.put(quote)
            return quote

        def ping() -> CheckResult:
            live = sessions.current() is not None
            return CheckResult(ok=True, message="ok" if live else "Paste a token first.", live=live)

        stack = LiveStack(
            broker_id=EXAMPLE.id,
            sessions=sessions,
            feed=feed,
            login_url=lambda: None,
            complete_login=sessions.store,
            pull_quote=pull_quote,
            fetch_master=lambda: "",
            exchange_of=lambda inst: "EX_FNO" if inst.segment in ("FUT", "OPT") else "EX_CASH",
            ping=ping,
            diagnostics=lambda token, exchange, now: {"token": token, "exchange": exchange},
            index_tokens={"NIFTY": "1"},
        )
        self.stacks.append(stack)
        return stack
