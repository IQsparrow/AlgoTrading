"""A made-up gold perpetual, for working and testing without any exchange. Always SIMULATED.

It follows the same sequence rules as the Binance stream, from a seed, so a run repeats exactly.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any

from app.orderflow.adapters.base import AdapterHealth, FeedError
from app.orderflow.types import (
    DepthSnapshot,
    DepthUpdate,
    InstrumentSpec,
    Level,
    Side,
    TradePrint,
)

MOCK_INSTRUMENT = InstrumentSpec(
    venue="mock",
    symbol="XAUUSDT-MOCK",
    instrument_type="PERPETUAL",
    base_asset="XAU",
    quote_asset="USDT",
    tick_size=Decimal("0.01"),
    step_size=Decimal("0.001"),
    price_precision=2,
    qty_precision=3,
    contract_multiplier=Decimal(1),
    data_source="mock",
    simulated=True,
)
LEVELS = 100
START_MID = 400_000  # ticks: 4000.00


class MockAdapter:
    venue = "mock"
    label = "Mock gold (simulated, no network)"
    simulated = True
    trade_history = False  # its numbers start again at every run

    def __init__(self, *, now_ms: Callable[[], int], interval: float = 0.1, seed: int = 7) -> None:
        self._now_ms = now_ms
        self._interval = interval
        self._random = random.Random(seed)
        self._mid = START_MID
        self._bids = {self._mid - i: self._qty() for i in range(1, LEVELS + 1)}
        self._asks = {self._mid + i: self._qty() for i in range(1, LEVELS + 1)}
        self._update_id = 1000
        self._trade_id = 0
        self._health = AdapterHealth()

    def _qty(self) -> int:
        return self._random.randint(100, 40_000)

    async def connect(self) -> None:
        self._health = AdapterHealth(connected=True)

    async def disconnect(self) -> None:
        self._health.connected = False

    def get_health_status(self) -> AdapterHealth:
        return self._health

    async def get_instruments(self) -> list[InstrumentSpec]:
        return [MOCK_INSTRUMENT]

    async def fetch_snapshot(self, instrument: InstrumentSpec) -> DepthSnapshot:
        now = self._now_ms()
        return DepthSnapshot(
            self._update_id,
            tuple(sorted(self._bids.items(), reverse=True)),
            tuple(sorted(self._asks.items())),
            now,
            now,
        )

    async def fetch_trades(
        self, instrument: InstrumentSpec, from_id: int, limit: int
    ) -> list[TradePrint]:
        raise FeedError("the mock keeps no history")

    def next_update(self) -> DepthUpdate:
        previous = self._update_id
        self._mid += self._random.choice((-1, 0, 0, 0, 1))
        bids: dict[int, int] = {}
        asks: dict[int, int] = {}
        # A moved price first clears the levels it passed, so the book can never cross.
        bids.update({p: 0 for p in self._bids if p >= self._mid})
        asks.update({p: 0 for p in self._asks if p <= self._mid})
        for _ in range(self._random.randint(2, 6)):
            offset = self._random.randint(1, 20)
            bids[self._mid - offset] = self._qty()
            asks[self._mid + self._random.randint(1, 20)] = self._qty()
        for book, changes in ((self._bids, bids), (self._asks, asks)):
            for price, qty in changes.items():
                if qty:
                    book[price] = qty
                else:
                    book.pop(price, None)
        self._update_id = previous + self._random.randint(1, 5)
        now = self._now_ms()
        return DepthUpdate(
            previous + 1,
            self._update_id,
            previous,
            _levels(bids),
            _levels(asks),
            now,
            now,
        )

    def next_trade(self) -> TradePrint:
        self._trade_id += 1
        side: Side = self._random.choice(("BUY", "SELL"))
        price = min(self._asks) if side == "BUY" else max(self._bids)
        qty = self._random.randint(1, 3000)
        now = self._now_ms()
        return TradePrint(self._trade_id, price, qty, qty, side, now, now, "mock")

    async def subscribe_depth(self, instrument: InstrumentSpec) -> AsyncIterator[DepthUpdate]:
        while True:
            await asyncio.sleep(self._interval)
            self._health.messages += 1
            yield self.next_update()

    async def subscribe_trades(self, instrument: InstrumentSpec) -> AsyncIterator[TradePrint]:
        while True:
            await asyncio.sleep(self._interval * 2)
            self._health.messages += 1
            yield self.next_trade()

    def subscribe_candles(self, instrument: InstrumentSpec, timeframe: str) -> AsyncIterator[Any]:
        raise NotImplementedError("candles are not part of the proof of concept (OF-104)")


def _levels(changes: dict[int, int]) -> tuple[Level, ...]:
    return tuple(sorted(changes.items()))
