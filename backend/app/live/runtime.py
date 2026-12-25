"""Process-wide live objects: one quote book, one broker stack, one runner (D80, D92).

The stack comes from whichever broker the live connection names (`set_live`), built through the
broker contract; with no live connection the `.env` Flattrade values are used. The token lives in
memory, so a second backend process cannot use it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.brokers import registry
from app.brokers.contract import BrokerCredentials
from app.brokers.live import BrokerSession, LiveContext, LiveFeed, LiveStack
from app.core.config import Settings, get_settings
from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db import base as db_base
from app.live.quotes import Quote, QuoteBook, rules_from_settings
from app.live.runner import LiveRunner
from app.live.tick_recorder import get_tick_log, run_tick_log

DEFAULT_BROKER = "flattrade"


@dataclass
class LiveRuntime:
    settings: Settings
    sessions: BrokerSession
    quotes: QuoteBook
    client: Any  # the broker's own client; broker-neutral code uses `stack`
    runner: LiveRunner
    feed: LiveFeed
    stack: LiveStack | None = None
    broker_id: str = DEFAULT_BROKER


_runtime: LiveRuntime | None = None
_live_broker: str | None = None
_live_credentials: BrokerCredentials | None = None
restart_needed = False  # the live broker changed while the runner was running (D92)
feed_supervised = False  # True while run_feed_supervisor keeps a feed loop running
FEED_RECHECK_SECONDS = 2.0


def _env_credentials() -> BrokerCredentials:
    """The .env Flattrade values as a fallback connection (D90)."""
    settings = get_settings()
    return BrokerCredentials(
        secrets={
            "api_key": settings.flattrade_api_key,
            "api_secret": settings.flattrade_api_secret.get_secret_value(),
        },
        config={
            "redirect_url": settings.flattrade_redirect_url,
            "expected_ip": settings.flattrade_expected_ip,
            "body_encoding": settings.flattrade_body_encoding,
            "scrip_master_url_nfo": settings.flattrade_scrip_master_url_nfo,
        },
    )


def live_selection() -> tuple[str, BrokerCredentials]:
    """The broker and values that feed live trading: the live connection, else .env Flattrade."""
    if _live_broker is not None and _live_credentials is not None:
        return _live_broker, _live_credentials
    return DEFAULT_BROKER, _env_credentials()


def _live_credentials_now() -> BrokerCredentials:
    return live_selection()[1]


def set_live(broker_id: str | None, credentials: BrokerCredentials | None) -> None:
    """Called when the live broker connection changes.

    Same broker, different values: the session ends, because the token belongs to the old keys.
    Different broker: the stack is rebuilt on next use; if the runner is running, the running
    stack stays and `restart_needed` is set, because a feed cannot be swapped under the runner.
    """
    global _live_broker, _live_credentials, _runtime, restart_needed
    before_id, before = live_selection()
    _live_broker, _live_credentials = broker_id, credentials
    after_id, after = live_selection()
    if _runtime is None:
        return
    if after_id != _runtime.broker_id:
        if get_settings().live_runner_enabled:
            restart_needed = True
        else:
            _runtime = None
        return
    restart_needed = False
    if after_id == before_id and dict(after.secrets) != dict(before.secrets):
        _runtime.sessions.clear()


def _on_quote(runner: LiveRunner, quote: Quote) -> None:
    """Every stored quote goes to the runner, then to the tick recorder (C-5)."""
    runner.on_quote_applied(quote)
    get_tick_log().on_quote(quote)


def _session() -> Session:
    session: Session = db_base.SessionLocal()
    return session


def get_runtime() -> LiveRuntime:
    global _runtime
    if _runtime is None:
        settings = get_settings()
        broker_id, _ = live_selection()
        integration = registry.get(broker_id)
        build = getattr(integration, "build_live", None)
        if build is None:
            raise ValidationError(f"{integration.descriptor.name} has no live market data")
        quotes = QuoteBook()
        runner_box: list[LiveRunner] = []
        stack: LiveStack = build(
            LiveContext(
                settings=settings,
                quotes=quotes,
                clock=now_utc,
                credentials=_live_credentials_now,
                on_quote=lambda quote: _on_quote(runner_box[0], quote),
            )
        )
        runner = LiveRunner(
            session_factory=_session,
            sessions=stack.sessions,
            quotes=quotes,
            rules=rules_from_settings(settings),
            settings=settings,
            pull_quote=stack.pull_quote,
            fetch_master=stack.fetch_master,
            exchange_of=stack.exchange_of,
        )
        runner_box.append(runner)
        runner.attach(stack.feed)
        _runtime = LiveRuntime(
            settings=settings,
            sessions=stack.sessions,
            quotes=quotes,
            client=stack.client,
            runner=runner,
            feed=stack.feed,
            stack=stack,
            broker_id=broker_id,
        )
    return _runtime


def live_stack() -> LiveStack:
    """The broker-neutral stack of the running runtime."""
    runtime = get_runtime()
    if runtime.stack is None:
        # A runtime assembled by hand from Flattrade parts (tests, the walk harness).
        from app.brokers.flattrade import stack_from

        runtime.stack = stack_from(
            client=runtime.client,
            sessions=runtime.sessions,  # type: ignore[arg-type]
            feed=runtime.feed,  # type: ignore[arg-type]
            quotes=runtime.quotes,
        )
    return runtime.stack


def feed_reason(state: str, stale: bool) -> str:
    """Why the feed is in this state, in words the Connections screen can show."""
    if not feed_supervised:
        return (
            "The live feed is not started on this server: set LIVE_FEED_ENABLED=true in .env "
            "and restart the backend."
        )
    return {
        "IDLE": "The feed is starting.",
        "NO_TOKEN": "Waiting for the Flattrade login.",
        "CONNECTING": "Connecting to the Flattrade feed.",
        "BACKOFF": "The feed connection dropped; reconnecting.",
        "TOKEN_EXPIRED": "The Flattrade session expired; log in again.",
        "STOPPED": "The feed stopped.",
    }.get(state, "Receiving ticks." if not stale else "Connected, but no ticks recently.")


async def run_feed_supervisor(stop: asyncio.Event) -> None:
    """Keep the feed of the *current* runtime running until `stop`.

    The runtime is rebuilt when the live broker connection changes (`set_live`); a feed started
    once at startup would then belong to a discarded runtime and the new one would sit IDLE.
    This loop notices the swap, stops the old feed and starts the new one.
    """
    global feed_supervised
    feed_supervised = True
    recorder = asyncio.create_task(run_tick_log(stop, _session))  # C-5: runs with the feed
    try:
        while not stop.is_set():
            runtime = get_runtime()
            inner = asyncio.Event()
            task = asyncio.create_task(runtime.feed.run(inner))
            while not stop.is_set() and _runtime is runtime and not task.done():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=FEED_RECHECK_SECONDS)
                except TimeoutError:
                    pass
            inner.set()
            await asyncio.gather(task, return_exceptions=True)
    finally:
        feed_supervised = False
        if not stop.is_set():
            recorder.cancel()  # the supervisor ended on its own: do not wait for `stop`
        await asyncio.gather(recorder, return_exceptions=True)
