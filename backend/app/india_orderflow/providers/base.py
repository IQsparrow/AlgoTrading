"""What every provider must deliver, and what it says it can prove (docs/indian-orderflow/03).

Engines and screens never ask which provider this is. They read `Capabilities`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from app.india_orderflow.events import Contract, Event, Quality
from app.orderflow.adapters.base import FeedError, RateLimited

__all__ = [
    "BookMode",
    "Capabilities",
    "DepthMode",
    "FeedError",
    "PlanEnded",
    "Proof",
    "Provider",
    "ProviderStatus",
    "RateLimited",
    "Subscription",
    "TokenEnded",
    "Trades",
    "plan_depth",
]


class TokenEnded(FeedError):
    """The provider refused the token. Retrying cannot help: the owner has to renew it."""


class PlanEnded(FeedError):
    """A paid plan this feed needs is no longer active. Nothing falls back to guessed data."""


class Proof(StrEnum):
    DOCUMENTED = "DOCUMENTED"  # read in the provider's own pages
    VERIFIED = "VERIFIED"  # seen in real messages
    NOT_YET_TESTED = "NOT_YET_TESTED"


class BookMode(StrEnum):
    PICTURE = "PICTURE"  # each message replaces the book
    CHANGES = "CHANGES"  # a first picture, then changes checked by sequence number


class Trades(StrEnum):
    NONE = "NONE"
    PRINTS = "PRINTS"  # every trade, without the side that started it
    WITH_SIDE = "WITH_SIDE"


@dataclass(frozen=True)
class DepthMode:
    name: str  # as the provider names it in a subscription
    levels: int  # a side
    max_instruments: int


@dataclass(frozen=True)
class Capabilities:
    provider: str
    label: str
    depth_modes: tuple[DepthMode, ...]  # deepest first
    book_mode: BookMode
    sequence: bool
    trades: Trades
    last_trade: bool  # last traded quantity and day volume on each update
    order_count: bool
    open_interest: bool
    history_candles: bool
    history_depth: bool
    history_trades: bool
    connections: int
    may_be_shown_to_others: bool
    cost_note: str
    simulated: bool = False
    max_instruments: int | None = None  # over all modes together, when the provider has one
    proof: Mapping[str, Proof] = field(default_factory=dict)  # by field name of this class

    @property
    def depth_levels(self) -> int:
        return max((mode.levels for mode in self.depth_modes), default=0)

    @property
    def best_quality(self) -> Quality:
        """The best label a book from this provider can carry."""
        return Quality.VERIFIED if self.sequence else Quality.PROVIDER_AGGREGATED

    def proof_of(self, name: str) -> Proof:
        return self.proof.get(name, Proof.NOT_YET_TESTED)

    @property
    def flow_state(self) -> str:
        """Whether footprint, delta and CVD can be shown, in the words of the feed check."""
        if self.trades is Trades.WITH_SIDE:
            proven = self.proof_of("trades") is Proof.VERIFIED
            return "VERIFIED_SUPPORTED" if proven else "NOT_YET_TESTED"
        if self.trades is Trades.PRINTS:
            return "ESTIMATED_ONLY"
        # No trades at all: an estimate from the day volume is decided by measurement.
        return "NOT_YET_TESTED" if self.last_trade else "NOT_SUPPORTED"

    def to_public(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "label": self.label,
            "simulated": self.simulated,
            "depth_levels": self.depth_levels,
            "depth_modes": [
                {"name": m.name, "levels": m.levels, "max_instruments": m.max_instruments}
                for m in self.depth_modes
            ],
            "max_instruments": self.max_instruments,
            "book_mode": self.book_mode.value,
            "sequence": self.sequence,
            "trades": self.trades.value,
            "last_trade": self.last_trade,
            "order_count": self.order_count,
            "open_interest": self.open_interest,
            "history": {
                "candles": self.history_candles,
                "depth": self.history_depth,
                "trades": self.history_trades,
            },
            "connections": self.connections,
            "may_be_shown_to_others": self.may_be_shown_to_others,
            "cost_note": self.cost_note,
            "best_quality": self.best_quality.value,
            "flow_state": self.flow_state,
            "proof": {name: state.value for name, state in sorted(self.proof.items())},
        }


@dataclass(frozen=True)
class Subscription:
    contract: Contract
    key: str  # the provider's own name for the contract
    mode: DepthMode


@dataclass
class ProviderStatus:
    connected: bool = False
    messages: int = 0
    bytes_received: int = 0
    invalid: int = 0  # messages or parts of one that were refused
    unknown_keys: int = 0  # data for something we did not ask for
    modes_seen: set[str] = field(default_factory=set)  # as the provider names them back
    problems: list[str] = field(default_factory=list)  # the latest few, without any secret


class Provider(Protocol):
    capabilities: Capabilities

    async def set_subscriptions(self, wanted: Sequence[Subscription]) -> None:
        """What to stream. Kept across reconnects; changes go out on an open connection."""
        ...

    def events(self) -> AsyncIterator[Event]:
        """Connect, subscribe and stream until the connection fails. Raises `FeedError`:
        `TokenEnded` and `PlanEnded` mean a retry cannot help."""
        ...

    async def close(self) -> None: ...

    def status(self) -> ProviderStatus: ...


def plan_depth(
    capabilities: Capabilities, ranked: Sequence[str]
) -> tuple[dict[str, DepthMode], list[str]]:
    """Which depth each contract gets: the deepest mode goes to the top of the owner's list, the
    next mode to those after, within each mode's limit and the provider's total. Returns the plan
    and the contracts that did not fit."""
    plan: dict[str, DepthMode] = {}
    left = list(dict.fromkeys(ranked))
    total = capabilities.max_instruments
    for mode in capabilities.depth_modes:
        room = mode.max_instruments if total is None else min(mode.max_instruments, total)
        take, left = left[:room], left[room:]
        plan.update(dict.fromkeys(take, mode))
        if total is not None:
            total -= len(take)
    return plan, left
