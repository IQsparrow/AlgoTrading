"""The gold perpetuals each source offers, asked at most once an hour."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

from app.orderflow.adapters.base import FeedError, MarketDataAdapter
from app.orderflow.types import InstrumentSpec, InvalidData

KEEP_MS = 3_600_000
RETRY_MS = 30_000  # after a failure


@dataclass
class Listing:
    instruments: list[InstrumentSpec] = field(default_factory=list)
    checked_ms: int | None = None  # when the list was last read successfully
    error: str = ""
    tried_ms: int | None = None


class InstrumentRegistry:
    def __init__(
        self, adapters: dict[str, Callable[[], MarketDataAdapter]], clock: Callable[[], int]
    ) -> None:
        self._adapters = adapters
        self._clock = clock
        self._known = {source: Listing() for source in adapters}
        self._lock = asyncio.Lock()

    async def read(self, source: str) -> Listing:
        """The list, from memory while it is fresh. A failed read keeps the older list, with the
        error beside it."""
        async with self._lock:
            listing = self._known[source]
            now = self._clock()
            wait = RETRY_MS if listing.error else KEEP_MS
            if listing.tried_ms is not None and now - listing.tried_ms < wait:
                return listing
            listing.tried_ms = now
            adapter = self._adapters[source]()
            try:
                await adapter.connect()
                listing.instruments = await adapter.get_instruments()
                listing.checked_ms, listing.error = now, ""
            except (FeedError, InvalidData) as exc:
                listing.error = str(exc)
            finally:
                await adapter.disconnect()
            return listing
