"""Upstox behind the broker contract (D90): the Connections screen stores its token encrypted.

Market data for the Indian order flow only (docs/indian-orderflow). It does not declare live
quotes, so it cannot be chosen as the broker that paper trading reads prices from; its feed is
`app.india_orderflow.providers.upstox`.
"""

from __future__ import annotations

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

BROKER_ID = "upstox"
PLANS = ("standard", "plus")

DESCRIPTOR = BrokerDescriptor(
    id=BROKER_ID,
    name="Upstox (market data for order flow)",
    auth="token",
    daily_login=False,
    capabilities=frozenset(
        {
            Capability.LIVE_DEPTH,
            Capability.HISTORY_INTRADAY,
            Capability.HISTORY_DAILY,
            Capability.INSTRUMENT_MASTER,
        }
    ),
    fields=(
        FieldSpec(
            "access_token",
            "Analytics token",
            secret=True,
            help="Make it on Upstox's Developer Apps page. It is read only and lasts one year.",
        ),
        FieldSpec(
            "plan",
            "Upstox plan",
            required=False,
            choices=PLANS,
            help="Leave as standard (free, 5 levels). Plus is a paid plan with 30 levels.",
        ),
    ),
    docs_url="https://upstox.com/developer/api-documentation/analytics-token/",
    notes=(
        "Read-only market data for your own use. Upstox does not allow showing it to other "
        "users, so the order-flow screens are for the owner only."
    ),
    data_cost="Free with an Upstox account (standard plan).",
)


class UpstoxIntegration:
    descriptor = DESCRIPTOR

    def validate(self, credentials: BrokerCredentials) -> list[str]:
        problems = missing_required(DESCRIPTOR, credentials) + bad_choices(DESCRIPTOR, credentials)
        token = credentials.get("access_token").strip()
        if token and (len(token) < 20 or any(ch.isspace() for ch in token)):
            problems.append("Analytics token does not look complete: paste the whole token")
        return problems

    def login_url(self, credentials: BrokerCredentials) -> str | None:
        del credentials
        return None  # a pasted token: there is no browser step

    def check(self, credentials: BrokerCredentials) -> CheckResult:
        """Without a network call: the token is proven when the feed first connects, and Feed
        health then says whether Upstox accepted it."""
        problems = self.validate(credentials)
        if problems:
            return CheckResult(ok=False, message="; ".join(problems))
        return CheckResult(
            ok=True,
            message="The token is saved. Start the Indian order-flow feed to check it with Upstox.",
        )


registry.register(UpstoxIntegration())
