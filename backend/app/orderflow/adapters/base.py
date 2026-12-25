"""What a market-data adapter provides. Market data only: there is no order method, on purpose."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol

from app.orderflow.types import DepthSnapshot, DepthUpdate, InstrumentSpec, TradePrint


class FeedError(RuntimeError):
    """The venue could not be reached or closed the stream. The collector reconnects."""


class RateLimited(FeedError):
    def __init__(self, message: str, retry_after: float) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class AdapterHealth:
    connected: bool = False
    clock_offset_ms: int = 0  # venue clock minus ours, used to read latency honestly
    bytes_received: int = 0
    messages: int = 0


class MarketDataAdapter(Protocol):
    venue: str
    label: str
    simulated: bool
    trade_history: bool  # True when `fetch_trades` can answer

    async def connect(self) -> None: ...
    async def disconnect(self) -> None: ...
    async def get_instruments(self) -> list[InstrumentSpec]:
        """Gold perpetual instruments on this venue, the preferred one first."""
        ...

    async def fetch_snapshot(self, instrument: InstrumentSpec) -> DepthSnapshot: ...
    async def fetch_trades(
        self, instrument: InstrumentSpec, from_id: int, limit: int
    ) -> list[TradePrint]:
        """Past trades from number `from_id` on, in order."""
        ...

    def subscribe_depth(self, instrument: InstrumentSpec) -> AsyncIterator[DepthUpdate]: ...
    def subscribe_trades(self, instrument: InstrumentSpec) -> AsyncIterator[TradePrint]: ...
    def subscribe_candles(
        self, instrument: InstrumentSpec, timeframe: str
    ) -> AsyncIterator[Any]: ...
    def get_health_status(self) -> AdapterHealth: ...
