"""DataAdapter interface: every provider (CSV, free source, paid later) implements this."""
from __future__ import annotations

from abc import ABC, abstractmethod

from app.data.types import FetchResult


class DataAdapter(ABC):
    name: str

    @abstractmethod
    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        """Return raw bars for one instrument/timeframe. Must not validate or persist."""
