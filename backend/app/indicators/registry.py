"""Indicator registry: names, default params, validation and dispatch (docs/05, docs/06)."""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.indicators import functions as fn

MAX_PERIOD = 500

# Whitelist from docs/06 with default parameters. Names are the API identifiers.
DEFAULTS: dict[str, dict[str, int]] = {
    "EMA": {"period": 20},
    "SMA": {"period": 50},
    "RSI": {"period": 14},
    "ATR": {"period": 14},
    "MACD": {"fast": 12, "slow": 26, "signal": 9},
    "VWAP": {},
}


@dataclass(frozen=True)
class OhlcvSeries:
    """Columnar bars in ascending time order. `sessions` is the IST trading-day key per bar."""

    high: Sequence[Decimal]
    low: Sequence[Decimal]
    close: Sequence[Decimal]
    volume: Sequence[Decimal]
    sessions: Sequence[Hashable]


def normalize_params(name: str, supplied: Mapping[str, int]) -> dict[str, int]:
    """Fill defaults and reject unknown names, unknown params, and out-of-range values."""
    if name not in DEFAULTS:
        raise ValueError(f"unknown indicator {name}")
    allowed = DEFAULTS[name]
    unknown = sorted(key for key in supplied if key not in allowed)
    if unknown:
        raise ValueError(f"{name} does not take {', '.join(unknown)}")
    params = {key: supplied.get(key, default) for key, default in allowed.items()}
    for key, value in params.items():
        if not 1 <= value <= MAX_PERIOD:
            raise ValueError(f"{key} must be between 1 and {MAX_PERIOD}")
    if name == "MACD" and params["fast"] >= params["slow"]:
        raise ValueError("MACD requires fast < slow")
    return params


def compute(name: str, params: Mapping[str, int], data: OhlcvSeries) -> dict[str, fn.Series]:
    """Run one indicator. Returns named output columns (e.g. MACD has three)."""
    if name == "EMA":
        return {"value": fn.ema(data.close, params["period"])}
    if name == "SMA":
        return {"value": fn.sma(data.close, params["period"])}
    if name == "RSI":
        return {"value": fn.rsi(data.close, params["period"])}
    if name == "ATR":
        return {"value": fn.atr(data.high, data.low, data.close, params["period"])}
    if name == "MACD":
        return fn.macd(data.close, params["fast"], params["slow"], params["signal"])
    if name == "VWAP":
        return {"value": fn.vwap(data.high, data.low, data.close, data.volume, data.sessions)}
    raise ValueError(f"unknown indicator {name}")
