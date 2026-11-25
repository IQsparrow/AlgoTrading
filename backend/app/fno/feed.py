"""Synthetic futures bars: the underlying series scaled by a decaying basis.
Not a second random walk."""

from __future__ import annotations

from datetime import datetime

from app.data.adapters.base import DataAdapter
from app.data.synthetic import SOURCE_NAME, SyntheticAdapter
from app.data.types import FetchResult
from app.fno.synthetic import ContractSpec, scale_bar


class FutureSyntheticAdapter(DataAdapter):
    """Prices are `SyntheticAdapter` bars of the underlying, scaled by `basis_factor`.
    Same source name."""

    name = SOURCE_NAME

    def __init__(self, spec: ContractSpec, now: datetime | None = None) -> None:
        self.spec = spec
        self._inner = SyntheticAdapter(now)

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        result = self._inner.fetch(
            symbol=self.spec.underlying, exchange=exchange, timeframe=timeframe
        )
        bars = [scale_bar(bar, self.spec.expiry, self.spec.tick_size) for bar in result.bars]
        return FetchResult(bars=bars, rejected_rows=result.rejected_rows)
