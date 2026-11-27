"""The contract every broker integration fulfils (D90). Market data only (D75)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal, Protocol


class Capability(StrEnum):
    """What a broker integration can supply. There is no order capability on purpose (D75)."""

    LIVE_QUOTES = "live_quotes"  # streaming last price and top of book
    LIVE_DEPTH = "live_depth"  # streaming market depth
    QUOTE_SNAPSHOT = "quote_snapshot"  # one quote over REST
    HISTORY_INTRADAY = "history_intraday"
    HISTORY_DAILY = "history_daily"
    OPTION_CHAIN = "option_chain"
    INSTRUMENT_MASTER = "instrument_master"  # daily contract list with lot sizes


AuthKind = Literal["redirect", "token"]
# redirect: the user logs in on the broker's page and the broker redirects back with a code.
# token: the user pastes a long-lived access token; there is no browser step.


@dataclass(frozen=True)
class FieldSpec:
    """One value the user supplies for a connection. `secret` values are encrypted at rest and
    never returned by any API."""

    name: str
    label: str
    secret: bool = False
    required: bool = True
    help: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class BrokerDescriptor:
    id: str
    name: str
    auth: AuthKind
    capabilities: frozenset[Capability]
    fields: tuple[FieldSpec, ...]
    docs_url: str = ""
    notes: str = ""
    daily_login: bool = False  # the session ends every day and the user must log in again
    data_cost: str = ""  # shown to the user; never used in logic

    def field_names(self, *, secret: bool) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.secret is secret)

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "auth": self.auth,
            "capabilities": sorted(c.value for c in self.capabilities),
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "secret": f.secret,
                    "required": f.required,
                    "help": f.help,
                    "choices": list(f.choices),
                }
                for f in self.fields
            ],
            "docs_url": self.docs_url,
            "notes": self.notes,
            "daily_login": self.daily_login,
            "data_cost": self.data_cost,
            "orders": False,
        }


@dataclass(frozen=True)
class BrokerCredentials:
    """Decrypted values for one connection. Never logged: `secrets` is hidden from repr."""

    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)
    config: Mapping[str, str] = field(default_factory=dict)

    def get(self, name: str, default: str = "") -> str:
        if name in self.secrets:
            return self.secrets[name]
        return self.config.get(name, default)


@dataclass(frozen=True)
class CheckResult:
    """Outcome of "Test connection". `live` says whether the broker itself was asked."""

    ok: bool
    message: str
    live: bool = False


class BrokerIntegration(Protocol):
    """One broker. Implementations hold no per-user state; credentials are passed in."""

    descriptor: BrokerDescriptor

    def validate(self, credentials: BrokerCredentials) -> list[str]:
        """Problems with the supplied values, found without any network call."""
        ...

    def login_url(self, credentials: BrokerCredentials) -> str | None:
        """Where the user logs in (redirect auth). None for token auth."""
        ...

    def check(self, credentials: BrokerCredentials) -> CheckResult:
        """Read-only check. May make one market-data call when a session exists."""
        ...


class HasFields(Protocol):
    @property
    def fields(self) -> tuple[FieldSpec, ...]: ...


def missing_required(descriptor: HasFields, credentials: BrokerCredentials) -> list[str]:
    return [
        f"{spec.label} is required"
        for spec in descriptor.fields
        if spec.required and not credentials.get(spec.name).strip()
    ]


def bad_choices(descriptor: HasFields, credentials: BrokerCredentials) -> list[str]:
    problems = []
    for spec in descriptor.fields:
        value = credentials.get(spec.name).strip()
        if spec.choices and value and value not in spec.choices:
            problems.append(f"{spec.label} must be one of: {', '.join(spec.choices)}")
    return problems
