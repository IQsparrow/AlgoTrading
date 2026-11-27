"""Flattrade behind the broker contract (D90). The client and feed live in `app/live`."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from app.brokers import registry
from app.brokers.contract import (
    BrokerCredentials,
    BrokerDescriptor,
    Capability,
    CheckResult,
    FieldSpec,
    bad_choices,
    missing_required,
)
from app.brokers.live import LiveContext, LiveStack
from app.core.config import get_settings
from app.core.errors import AppError
from app.live.feed import FlattradeFeed, Frame, WebsocketsTransport
from app.live.flattrade_api import FlattradeClient, FlattradeCredentials
from app.live.master import LIVE_INDEX_TOKENS, nse_venue
from app.live.quotes import Quote, QuoteBook
from app.live.session import SessionStore

BROKER_ID = "flattrade"

DESCRIPTOR = BrokerDescriptor(
    id=BROKER_ID,
    name="Flattrade (Pi Connect)",
    auth="redirect",
    daily_login=True,
    capabilities=frozenset(
        {
            Capability.LIVE_QUOTES,
            Capability.LIVE_DEPTH,
            Capability.QUOTE_SNAPSHOT,
            Capability.HISTORY_INTRADAY,
            Capability.HISTORY_DAILY,
            Capability.OPTION_CHAIN,
            Capability.INSTRUMENT_MASTER,
        }
    ),
    fields=(
        FieldSpec("api_key", "API key", secret=True),
        FieldSpec("api_secret", "API secret", secret=True),
        FieldSpec(
            "redirect_url",
            "Redirect URL",
            required=False,
            help="Must match the URL registered on the API key.",
        ),
        FieldSpec(
            "expected_ip",
            "Registered static IP",
            required=False,
            help="Shown in the error message when Flattrade refuses the login by IP.",
        ),
        FieldSpec(
            "body_encoding",
            "Request encoding",
            required=False,
            choices=("form", "json"),
            help="Leave as form unless the diagnostics call fails with a parameter error.",
        ),
        FieldSpec(
            "scrip_master_url_nfo",
            "NFO scrip master URL",
            required=False,
            help="Copy the link from the DOWNLOAD button in the Pi docs (Scrip master).",
        ),
    ),
    docs_url="https://pi.flattrade.in/docs",
    notes="Log in on Flattrade's page every trading day. The token ends at about 05:00 IST.",
    data_cost="Free with a Flattrade account (exchange data fees not confirmed).",
)


def to_flattrade(credentials: BrokerCredentials) -> FlattradeCredentials:
    return FlattradeCredentials(
        api_key=credentials.get("api_key").strip(),
        api_secret=credentials.get("api_secret").strip(),
        redirect_url=credentials.get("redirect_url").strip(),
        expected_ip=credentials.get("expected_ip").strip(),
        body_encoding=credentials.get("body_encoding").strip() or "form",
        scrip_master_url_nfo=credentials.get("scrip_master_url_nfo").strip(),
    )


def stack_from(
    *, client: FlattradeClient, sessions: SessionStore, feed: FlattradeFeed, quotes: QuoteBook
) -> LiveStack:
    """Wrap Flattrade's client, session store and feed in the broker-neutral LiveStack (D92)."""

    def pull_quote(exchange: str, token: str, now: datetime) -> Quote | None:
        data: dict[str, Any] = client.call("GetQuotes", {"exch": exchange, "token": token})
        quotes.apply(Frame(kind="tf", exchange=exchange, token=token, data=data), now)
        return quotes.get(exchange, token)

    def ping() -> CheckResult:
        if sessions.current() is None:
            return CheckResult(ok=True, message="Log in with Connect to finish the check.")
        try:
            client.call("UserDetails", {})
        except AppError as exc:
            return CheckResult(ok=False, message=exc.message, live=True)
        return CheckResult(ok=True, message="Flattrade answered: the session is valid.", live=True)

    def diagnostics(instrument_token: str, exchange: str, now: datetime) -> dict[str, Any]:
        quotes_raw = client.call("GetQuotes", {"exch": exchange, "token": instrument_token})
        series = client.call(
            "TPSeries",
            {
                "exch": exchange,
                "token": instrument_token,
                "st": str(int((now - timedelta(hours=2)).timestamp())),
                "et": str(int(now.timestamp())),
                "intrv": "1",
            },
        )
        rows = series if isinstance(series, list) else []
        return {"quotes": quotes_raw, "series_rows": len(rows), "series_first_rows": rows[:3]}

    return LiveStack(
        broker_id=BROKER_ID,
        sessions=sessions,
        feed=feed,
        login_url=client.login_url,
        complete_login=client.exchange_code,
        pull_quote=pull_quote,
        fetch_master=client.download_scrip_master,
        exchange_of=nse_venue,
        ping=ping,
        diagnostics=diagnostics,
        index_tokens=LIVE_INDEX_TOKENS,
        client=client,
    )


class FlattradeIntegration:
    descriptor = DESCRIPTOR

    def build_live(self, context: LiveContext) -> LiveStack:
        settings = context.settings
        sessions = SessionStore()
        client = FlattradeClient(
            settings, sessions, credentials=lambda: to_flattrade(context.credentials())
        )

        def socket_login() -> tuple[str, str] | None:
            session = sessions.current()
            return None if session is None else (session.client, session.token)

        feed = FlattradeFeed(
            url=settings.flattrade_ws_url,
            credentials=socket_login,
            transport_factory=WebsocketsTransport,
            quotes=context.quotes,
            clock=context.clock,
            stale_seconds=settings.feed_stale_seconds,
            on_token_expired=sessions.clear,
            on_applied=context.on_quote,
        )
        return stack_from(client=client, sessions=sessions, feed=feed, quotes=context.quotes)

    def validate(self, credentials: BrokerCredentials) -> list[str]:
        problems = missing_required(DESCRIPTOR, credentials) + bad_choices(DESCRIPTOR, credentials)
        for name in ("redirect_url", "scrip_master_url_nfo"):
            value = credentials.get(name).strip()
            if value and not value.startswith(("http://", "https://")):
                problems.append(f"{name} must start with http:// or https://")
        return problems

    def login_url(self, credentials: BrokerCredentials) -> str | None:
        key = credentials.get("api_key").strip()
        if not key:
            return None
        return f"{get_settings().flattrade_auth_url}?app_key={quote(key)}"

    def check(self, credentials: BrokerCredentials) -> CheckResult:
        """Field check always. One read-only UserDetails call only when this connection is the
        live one and a session exists; otherwise the user is told to log in first."""
        problems = self.validate(credentials)
        if problems:
            return CheckResult(ok=False, message="; ".join(problems))
        from app.live import runtime as live_runtime

        live_id, live = live_runtime.live_selection()
        same_key = live.get("api_key").strip() == credentials.get("api_key").strip()
        if live_id != BROKER_ID or not same_key:
            return CheckResult(
                ok=True, message="Values look complete. Set this connection live to log in."
            )
        stack = live_runtime.live_stack()
        if stack.sessions.current() is None:
            return CheckResult(
                ok=True, message="Values look complete. Log in with Connect to finish the check."
            )
        return stack.ping()


registry.register(FlattradeIntegration())
