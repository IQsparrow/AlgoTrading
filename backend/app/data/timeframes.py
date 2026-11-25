"""Supported candle timeframes (docs/04, docs/05)."""
from __future__ import annotations

from typing import Literal

Timeframe = Literal["1m", "3m", "5m", "15m", "30m", "60m", "1d"]

INTERVAL_SECONDS: dict[str, int] = {
    "1m": 60,
    "3m": 180,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "60m": 3600,
    "1d": 86400,
}
