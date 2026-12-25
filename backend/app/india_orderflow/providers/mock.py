"""A made-up Indian market, for working and testing without Upstox. Always SIMULATED.

It has the shape of the free feed (five levels, day volume, no trades and no side) or of a paid
one with 200 levels, runs at any hour, and repeats exactly from its seed. Its contracts are made
from the day it runs on.
"""

from __future__ import annotations

import asyncio
import random
import zlib
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.core.time import IST
from app.india_orderflow.events import BookLevel, BookPicture, Contract, Event, FeedStatus, Tick
from app.india_orderflow.instruments import INDEX_TICK, Listing
from app.india_orderflow.providers.base import (
    Capabilities,
    DepthMode,
    ProviderStatus,
    Subscription,
)
from app.india_orderflow.providers.upstox import UPSTOX_STANDARD

SIMULATED = replace(
    UPSTOX_STANDARD,
    provider="SIMULATED",
    label="Simulated Indian market (no network)",
    simulated=True,
    may_be_shown_to_others=True,
    cost_note="Made-up numbers. Free.",
    proof={},
)
# The shape of a paid feed, so that the screens are ready for one before it is paid for.
SIMULATED_DEEP = replace(
    SIMULATED,
    provider="SIMULATED_DEEP",
    label="Simulated paid feed (200 levels, no network)",
    depth_modes=(DepthMode("d200", 200, 50),),
)


@dataclass(frozen=True)
class Market:
    price: int  # where it starts
    step: int  # between strikes
    lot: int
    tick: Decimal = Decimal("0.05")  # of its futures and, for a share, of the share
    index: bool = True


INDICES = {
    "NIFTY": Market(24000, 50, 65, Decimal("0.1")),
    "BANKNIFTY": Market(52000, 100, 30, Decimal("0.2")),
    "FINNIFTY": Market(25000, 50, 60),
    "MIDCPNIFTY": Market(12000, 25, 120),
    "NIFTYNXT50": Market(65000, 100, 25),
    "NIFTYFPI": Market(24000, 50, 65),
    "SENSEX": Market(80000, 100, 20),
    "SENSEX50": Market(25000, 100, 75),
    "BANKEX": Market(60000, 100, 30),
}
DEFAULT_NAMES = {"NIFTY": "NSE", "BANKNIFTY": "NSE"}
STRIKES_EACH_WAY = 10
OPTION_EXPIRIES = 3
TUESDAY = 1
OPTION_TICK = Decimal("0.05")


def market_of(name: str) -> Market:
    """Any other name is a share with a made-up price that is the same every time."""
    share = 500 + zlib.crc32(name.encode()) % 40 * 50
    return INDICES.get(name) or Market(share, 10, 500, index=False)


def simulated_listing(today: date, names: Mapping[str, str] = DEFAULT_NAMES) -> Listing:
    """For each name (and its exchange): the index or share, two futures four weeks apart, and
    options of the next three Tuesdays."""
    first = today + timedelta(days=(TUESDAY - today.weekday()) % 7)
    contracts: dict[str, Contract] = {}
    for name, exchange in names.items():
        market = market_of(name)
        spot = (
            Contract(exchange, "INDEX", name, "INDEX", INDEX_TICK, 1)
            if market.index
            else Contract(exchange, "EQ", name, "EQ", market.tick, 1)
        )
        found = [spot] + [
            Contract(exchange, "FO", name, "FUT", market.tick, market.lot, first + later)
            for later in (timedelta(0), timedelta(weeks=4))
        ]
        for week in range(OPTION_EXPIRIES):
            expiry = first + timedelta(weeks=week)
            for distance in range(-STRIKES_EACH_WAY, STRIKES_EACH_WAY + 1):
                strike = Decimal(market.price + distance * market.step)
                found += [
                    Contract(exchange, "FO", name, kind, OPTION_TICK, market.lot, expiry, strike)
                    for kind in ("CE", "PE")
                ]
        contracts.update({contract.id: contract for contract in found})
    return Listing("simulated", contracts, {cid: f"SIM|{cid}" for cid in contracts})


class SimulatedIndia:
    def __init__(
        self,
        *,
        now_ms: Callable[[], int],
        interval: float = 0.5,
        seed: int = 7,
        capabilities: Capabilities = SIMULATED,
    ) -> None:
        self.capabilities = capabilities
        self._now_ms = now_ms
        self._interval = interval
        self._random = random.Random(seed)
        self._spot: dict[str, Decimal] = {}  # by name, from when it is first asked for
        self._volume: dict[str, int] = {}
        self._wanted: list[Subscription] = []
        self._status = ProviderStatus()

    def status(self) -> ProviderStatus:
        return self._status

    async def set_subscriptions(self, wanted: Sequence[Subscription]) -> None:
        self._wanted = list(wanted)
        for sub in wanted:
            name = sub.contract.underlying
            self._spot.setdefault(name, Decimal(market_of(name).price))

    async def close(self) -> None:
        self._status.connected = False

    async def events(self) -> AsyncIterator[Event]:
        self._status.connected = True
        try:
            yield FeedStatus(
                self.capabilities.provider,
                self._now_ms(),
                {"NSE_FO": "NORMAL_OPEN"},
                self._now_ms(),
            )
            while True:
                for name in self._spot:
                    step = Decimal("0.1") if market_of(name).index else Decimal("0.05")
                    self._spot[name] += step * self._random.randint(-6, 6)
                for sub in list(self._wanted):
                    for event in self._update(sub.contract, sub.mode.levels):
                        self._status.messages += 1
                        yield event
                await asyncio.sleep(self._interval)
        finally:
            self._status.connected = False

    def _price(self, contract: Contract) -> int:
        """A plausible price in ticks: enough to look at, not a pricing model."""
        spot = self._spot[contract.underlying]
        weeks = 0
        if contract.expiry is not None:  # a later expiry costs more
            today = datetime.fromtimestamp(self._now_ms() / 1000, UTC).astimezone(IST).date()
            weeks = max(0, (contract.expiry - today).days // 7)
        if contract.kind in ("INDEX", "EQ"):
            price = spot
        elif contract.kind == "FUT":
            price = spot * (Decimal("1.0015") + weeks * Decimal("0.001"))
        else:
            strike = contract.strike or Decimal(0)
            inside = spot - strike if contract.kind == "CE" else strike - spot
            away = abs(spot - strike) / spot
            price = max(inside, Decimal(0)) + spot * max(
                (4 + 2 * weeks) * Decimal("0.001") - away / 5, Decimal("0.0002")
            )
        return max(20, int(price / contract.tick_size))

    def _update(self, contract: Contract, levels: int) -> list[Event]:
        now, middle = self._now_ms(), self._price(contract)
        provider = self.capabilities.provider
        if contract.kind == "INDEX":
            return [Tick(provider, contract.id, now, exchange_ms=now, last_price=middle)]
        qty = contract.lot_size * self._random.randint(1, 8)
        self._volume[contract.id] = self._volume.get(contract.id, 0) + qty

        def side(best: int, step: int) -> tuple[BookLevel, ...]:
            found, price = [], best
            for _ in range(levels):  # with holes, as in a real book
                if price <= 0:
                    break
                qty = contract.lot_size * self._random.randint(1, 60)
                found.append(BookLevel(price, qty))
                price += step * self._random.choice((1, 1, 1, 2, 3))
            return tuple(found)

        return [
            Tick(
                provider,
                contract.id,
                now,
                exchange_ms=now,
                last_price=middle,
                last_qty=qty,
                day_volume=self._volume[contract.id],
            ),
            BookPicture(
                provider,
                contract.id,
                now,
                side(middle - 1, -1),
                side(middle + 1, 1),
                levels_sent=levels,
                exchange_ms=now,
            ),
        ]
