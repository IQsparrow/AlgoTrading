"""Underlying key resolution, shared by chain, selectors, series, backtest, and paper."""

from __future__ import annotations

UNDERLYINGS: tuple[str, ...] = ("NIFTY", "BANKNIFTY", "RELIANCE", "TCS", "HDFCBANK")
# Instrument-master symbols mapped to the F&O underlying key.
UNDERLYING_ALIASES: dict[str, str] = {
    "NIFTY": "NIFTY",
    "NIFTY 50": "NIFTY",
    "BANKNIFTY": "BANKNIFTY",
    "NIFTY BANK": "BANKNIFTY",
    "RELIANCE": "RELIANCE",
    "TCS": "TCS",
    "HDFCBANK": "HDFCBANK",
}


def resolve_underlying(symbol: str) -> str | None:
    key = symbol.strip().upper()
    if key in UNDERLYING_ALIASES:
        return UNDERLYING_ALIASES[key]
    return key if key in UNDERLYINGS else None
