"""Process-wide live objects: one session store, one quote book, one client, one feed, one runner.

D80: run one backend process. The token lives in memory, so a second process cannot use it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.time import now_utc
from app.db import base as db_base
from app.live.feed import FlattradeFeed, WebsocketsTransport
from app.live.flattrade_api import FlattradeClient, FlattradeCredentials
from app.live.quotes import QuoteBook, rules_from_settings
from app.live.runner import LiveRunner
from app.live.session import SessionStore


@dataclass
class LiveRuntime:
    settings: Settings
    sessions: SessionStore
    quotes: QuoteBook
    client: FlattradeClient
    runner: LiveRunner
    feed: FlattradeFeed


_runtime: LiveRuntime | None = None
_live_credentials: FlattradeCredentials | None = None


def live_credentials() -> FlattradeCredentials:
    """The live connection's values (D90), or the .env values when no connection is live."""
    if _live_credentials is not None:
        return _live_credentials
    return FlattradeCredentials.from_settings(get_settings())


def set_live_credentials(credentials: FlattradeCredentials | None) -> None:
    """Called when the live broker connection changes. A different API key ends the session,
    because the token belongs to the old key."""
    global _live_credentials
    before = live_credentials().api_key
    _live_credentials = credentials
    if _runtime is not None and live_credentials().api_key != before:
        _runtime.sessions.clear()


def _session() -> Session:
    session: Session = db_base.SessionLocal()
    return session


def _credentials(sessions: SessionStore) -> tuple[str, str] | None:
    session = sessions.current()
    if session is None:
        return None
    return session.client, session.token


def _fetch_quote(client: FlattradeClient) -> Any:
    def fetch(exchange: str, token: str) -> dict[str, Any]:
        quote: dict[str, Any] = client.call("GetQuotes", {"exch": exchange, "token": token})
        return quote

    return fetch


def get_runtime() -> LiveRuntime:
    global _runtime
    if _runtime is None:
        settings = get_settings()
        sessions = SessionStore()
        quotes = QuoteBook()
        client = FlattradeClient(settings, sessions, credentials=live_credentials)
        runner = LiveRunner(
            session_factory=_session,
            sessions=sessions,
            quotes=quotes,
            rules=rules_from_settings(settings),
            settings=settings,
            fetch_quote=_fetch_quote(client),
            fetch_master=client.download_scrip_master,
        )
        feed = FlattradeFeed(
            url=settings.flattrade_ws_url,
            credentials=lambda: _credentials(sessions),
            transport_factory=WebsocketsTransport,
            quotes=quotes,
            clock=now_utc,
            stale_seconds=settings.feed_stale_seconds,
            on_token_expired=sessions.clear,
            on_applied=runner.on_quote_applied,
        )
        runner.attach(feed)
        _runtime = LiveRuntime(
            settings=settings,
            sessions=sessions,
            quotes=quotes,
            client=client,
            runner=runner,
            feed=feed,
        )
    return _runtime
