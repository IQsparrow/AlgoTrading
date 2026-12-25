"""Test kit for Indian order-flow providers (docs/indian-orderflow/03 section 7).

`assert_provider_conforms` is the bar every provider must clear. The simulated capabilities are
the feed shapes a paid provider may have, so the book, the collector and later the engines are
proven for them before any money is spent. Nothing here is used outside tests.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
from collections.abc import AsyncIterator, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from app.india_orderflow.events import (
    BookChange,
    BookLevel,
    BookPicture,
    BookSide,
    Contract,
    Event,
    Tick,
    Trade,
    TradeSide,
)
from app.india_orderflow.providers.base import (
    BookMode,
    Capabilities,
    DepthMode,
    Proof,
    ProviderStatus,
    Subscription,
    Trades,
)

ORDER_WORDS = re.compile(r"place|modify|cancel|order_|basket|gtt|oco|convert|margin", re.IGNORECASE)
PROVIDER_ID = re.compile(r"^[A-Z][A-Z0-9_]{2,31}$")
T0 = 1_798_517_700_000  # 2026-12-29 09:45 IST, a Tuesday inside market hours

NIFTY_FUT = Contract("NSE", "FO", "NIFTY", "FUT", Decimal("0.1"), 75, date(2026, 12, 29))
BANK_FUT = Contract("NSE", "FO", "BANKNIFTY", "FUT", Decimal("0.2"), 35, date(2026, 12, 29))
NIFTY_CE = Contract(
    "NSE", "FO", "NIFTY", "CE", Decimal("0.05"), 75, date(2026, 12, 29), Decimal(24000), True
)
NIFTY = Contract("NSE", "INDEX", "NIFTY", "INDEX", Decimal("0.01"), 1)


def capabilities(
    provider: str,
    modes: Sequence[DepthMode],
    *,
    book_mode: BookMode = BookMode.PICTURE,
    sequence: bool = False,
    trades: Trades = Trades.NONE,
    order_count: bool = False,
    max_instruments: int | None = None,
    proof: dict[str, Proof] | None = None,
) -> Capabilities:
    return Capabilities(
        provider=provider,
        label=f"Simulated: {provider}",
        depth_modes=tuple(modes),
        book_mode=book_mode,
        sequence=sequence,
        trades=trades,
        last_trade=True,
        order_count=order_count,
        open_interest=True,
        history_candles=False,
        history_depth=False,
        history_trades=False,
        connections=1,
        may_be_shown_to_others=False,
        cost_note="Simulated, for tests.",
        simulated=True,
        max_instruments=max_instruments,
        proof=proof or {},
    )


FREE_5 = capabilities("SIM_FREE_5", [DepthMode("full", 5, 2000)])
MIXED_30 = capabilities(
    "SIM_MIXED_30", [DepthMode("d30", 30, 2), DepthMode("d5", 5, 100)], max_instruments=100
)
DEEP_200 = capabilities(
    "SIM_DEEP_200",
    [DepthMode("d200", 200, 50)],
    book_mode=BookMode.CHANGES,
    sequence=True,
    order_count=True,
)
SPLIT_SIDES = capabilities("SIM_SPLIT_SIDES", [DepthMode("d20", 20, 50)])
TRADES_WITH_SIDE = capabilities(
    "SIM_TRADES_SIDE",
    [DepthMode("d20", 20, 50)],
    trades=Trades.WITH_SIDE,
    proof={"trades": Proof.VERIFIED},
)
TRADES_NO_SIDE = capabilities("SIM_TRADES_PRINTS", [DepthMode("d20", 20, 50)], trades=Trades.PRINTS)
SHAPES = (FREE_5, MIXED_30, DEEP_200, SPLIT_SIDES, TRADES_WITH_SIDE, TRADES_NO_SIDE)


def levels(best: int, count: int, *, step: int, qty: int = 100) -> tuple[BookLevel, ...]:
    """`count` levels from `best`, one tick apart: `step` -1 for bids, +1 for asks."""
    return tuple(BookLevel(best + step * i, qty + i) for i in range(count))


def picture(
    contract: Contract,
    best_bid: int,
    best_ask: int,
    count: int,
    *,
    at: int = T0,
    side: BookSide = "BOTH",
    sequence: int | None = None,
    provider: str = "SIM",
) -> BookPicture:
    return BookPicture(
        provider,
        contract.id,
        at,
        levels(best_bid, count, step=-1) if side != "ASK" else (),
        levels(best_ask, count, step=1) if side != "BID" else (),
        levels_sent=count,
        exchange_ms=at,
        side=side,
        sequence=sequence,
    )


def change(
    contract: Contract,
    sequence: int,
    prev: int,
    *,
    bids: Sequence[tuple[int, int]] = (),
    asks: Sequence[tuple[int, int]] = (),
    at: int = T0,
) -> BookChange:
    return BookChange(
        "SIM",
        contract.id,
        at,
        tuple(BookLevel(price, qty) for price, qty in bids),
        tuple(BookLevel(price, qty) for price, qty in asks),
        sequence,
        prev,
        exchange_ms=at,
    )


def tick(contract: Contract, price: int, *, at: int = T0, **more: Any) -> Tick:
    return Tick("SIM", contract.id, at, exchange_ms=at, last_price=price, **more)


def trade(
    contract: Contract, number: int, price: int, qty: int, side: TradeSide | None, at: int = T0
) -> Trade:
    source = None if side is None else "EXCHANGE"
    return Trade(
        "SIM", contract.id, at, price, qty, number, exchange_ms=at, side=side, side_source=source
    )


class SimulatedProvider:
    """Plays one script per connection: events, or an error to raise. With no script left the
    connection stays open and silent."""

    def __init__(self, caps: Capabilities, *scripts: Sequence[Event | Exception]) -> None:
        self.capabilities = caps
        self._scripts = [list(script) for script in scripts]
        self.wanted: list[Subscription] = []
        self.subscription_calls: list[list[str]] = []
        self.connections = 0
        self.closed = False
        self._status = ProviderStatus()

    async def set_subscriptions(self, wanted: Sequence[Subscription]) -> None:
        self.wanted = list(wanted)
        self.subscription_calls.append([sub.contract.id for sub in wanted])

    async def events(self) -> AsyncIterator[Event]:
        self.connections += 1
        if not self._scripts:
            await asyncio.Event().wait()
        self._status.connected = True
        try:
            for item in self._scripts.pop(0):
                if isinstance(item, Exception):
                    raise item
                self._status.messages += 1
                yield item
        finally:
            self._status.connected = False

    async def close(self) -> None:
        self.closed = True

    def status(self) -> ProviderStatus:
        return self._status


def assert_provider_conforms(provider: Any) -> None:
    caps: Capabilities = provider.capabilities
    assert PROVIDER_ID.match(caps.provider), "provider id is an upper-case slug"
    assert caps.label.strip()
    assert caps.depth_modes, "at least one depth mode"
    deepest_first = sorted(caps.depth_modes, key=lambda mode: -mode.levels)
    assert list(caps.depth_modes) == deepest_first, "deepest mode first"
    assert all(mode.levels > 0 and mode.max_instruments > 0 for mode in caps.depth_modes)
    assert len({mode.name for mode in caps.depth_modes}) == len(caps.depth_modes)
    assert caps.connections >= 1
    if caps.book_mode is BookMode.CHANGES:
        assert caps.sequence, "changes cannot be trusted without sequence numbers"
    names = {f.name for f in dataclasses.fields(Capabilities)}
    assert set(caps.proof) <= names, "proof is given by field name"

    # Nothing in a provider can place an order, and its public description is plain data.
    assert [name for name in dir(provider) if ORDER_WORDS.search(name)] == []
    public = json.loads(json.dumps(caps.to_public()))
    assert public["provider"] == caps.provider
    assert public["depth_levels"] == caps.depth_modes[0].levels
    # Verified figures need both: sequence numbers for the book, real sides for the flow.
    assert (public["best_quality"] == "VERIFIED") == caps.sequence
    if caps.trades is not Trades.WITH_SIDE:
        assert public["flow_state"] != "VERIFIED_SUPPORTED"

    for method in ("set_subscriptions", "events", "close", "status"):
        assert callable(getattr(provider, method)), f"{method} is missing"
    assert isinstance(provider.status(), ProviderStatus)
