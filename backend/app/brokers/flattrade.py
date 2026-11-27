"""Flattrade behind the broker contract (D90). The client and feed live in `app/live`."""

from __future__ import annotations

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
from app.core.config import get_settings
from app.core.errors import AppError
from app.live.flattrade_api import FlattradeCredentials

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


class FlattradeIntegration:
    descriptor = DESCRIPTOR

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
        from app.live.runtime import get_runtime, live_credentials

        runtime = get_runtime()
        if live_credentials().api_key != credentials.get("api_key").strip():
            return CheckResult(
                ok=True, message="Values look complete. Set this connection live to log in."
            )
        if runtime.sessions.current() is None:
            return CheckResult(
                ok=True, message="Values look complete. Log in with Connect to finish the check."
            )
        try:
            runtime.client.call("UserDetails", {})
        except AppError as exc:
            return CheckResult(ok=False, message=exc.message, live=True)
        return CheckResult(ok=True, message="Flattrade answered: the session is valid.", live=True)


registry.register(FlattradeIntegration())
