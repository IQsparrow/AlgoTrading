"""Placeholder F&O charge, margin, lot, and expiry settings (D56).

These numbers are NOT an official NSE, SEBI, or broker schedule. They exist so the engine can
itemize charges and size lots. Every consumer must surface `status` and `caveat`. Verify each
figure against the exchange circular and the broker charge sheet before relying on any P&L.
Changing a verified rate means a new model id, never an in-place edit of a model that has already
been stored on a run.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

RATES_AS_OF = date(2026, 11, 25)
RATES_STATUS = "RATES_TO_REVIEW"
RATES_CAVEAT = (
    "Rates are placeholders pending review against the NSE circular and the broker charge sheet. "
    "Do not rely on them."
)

# Round placeholders. Not copied from a charge sheet. Review before use.
FNO_RATES: dict[str, object] = {
    "rates_as_of": RATES_AS_OF.isoformat(),
    "status": RATES_STATUS,
    "caveat": RATES_CAVEAT,
    "brokerage_flat_inr": "20",
    "brokerage_cap_inr": "20",
    "stt_fut_sell": "0.0001",
    "stt_opt_sell_premium": "0.0005",
    "stt_opt_exercise_intrinsic": "0.001",
    "exchange_fut": "0.00002",
    "exchange_opt": "0.0003",
    "sebi": "0.000001",
    "stamp_buy_fut": "0.00002",
    "stamp_buy_opt": "0.00003",
    "gst": "0.18",
    "margin_pct": {
        "NIFTY": "0.10",
        "BANKNIFTY": "0.12",
        "DEFAULT": "0.15",
    },
    "lot_size": {
        "NIFTY": 50,
        "BANKNIFTY": 15,
        "RELIANCE": 250,
        "TCS": 150,
        "HDFCBANK": 550,
    },
    # 0 = Monday ... 4 = Friday. Configurable per underlying; not an exchange calendar.
    "expiry_weekday": {
        "NIFTY": 3,
        "BANKNIFTY": 2,
        "RELIANCE": 3,
        "TCS": 3,
        "HDFCBANK": 3,
        "DEFAULT": 3,
    },
    "basis_bps": "40",
    "basis_max_days": 30,
    "roll_days_before_expiry": 2,
    "no_entry_days_before_expiry": 1,
    "tick_size": "0.05",
    # Option pricing placeholders. Not an RBI print, a dividend forecast, or a market IV.
    "risk_free_rate": "0.06",
    "year_basis": 365,
    "chain_wings": 10,
    "dividend_yield": {
        "NIFTY": "0.012",
        "BANKNIFTY": "0.010",
        "DEFAULT": "0",
    },
    "iv": {
        "NIFTY": "0.15",
        "BANKNIFTY": "0.18",
        "DEFAULT": "0.20",
    },
    "strike_step": {
        "NIFTY": "50",
        "BANKNIFTY": "100",
        "RELIANCE": "10",
        "TCS": "10",
        "HDFCBANK": "10",
        "DEFAULT": "10",
    },
}


def _table(key: str) -> dict[str, object]:
    value = FNO_RATES[key]
    if not isinstance(value, dict):
        raise TypeError(f"FNO_RATES[{key}] must be a map")
    return value


def rate(key: str) -> Decimal:
    value = FNO_RATES[key]
    if isinstance(value, dict):
        raise TypeError(f"FNO_RATES[{key}] is a map, not a rate")
    return Decimal(str(value))


def margin_pct(underlying: str) -> Decimal:
    table = _table("margin_pct")
    raw = table.get(underlying, table["DEFAULT"])
    return Decimal(str(raw))


def _mapped(key: str, underlying: str) -> Decimal:
    table = _table(key)
    raw = table.get(underlying, table["DEFAULT"])
    return Decimal(str(raw))


def risk_free_rate() -> Decimal:
    return rate("risk_free_rate")


def dividend_yield(underlying: str) -> Decimal:
    return _mapped("dividend_yield", underlying)


def placeholder_iv(underlying: str) -> Decimal:
    return _mapped("iv", underlying)


def strike_step(underlying: str) -> Decimal:
    step = _mapped("strike_step", underlying)
    if step <= 0:
        raise ValueError(f"strike step for {underlying} must be positive")
    return step


def configured_lot_size(underlying: str) -> int:
    table = _table("lot_size")
    if underlying not in table:
        raise KeyError(f"no placeholder lot size for {underlying}")
    return int(str(table[underlying]))


def expiry_weekday(underlying: str) -> int:
    """Weekday the synthetic expiry calendar uses for this underlying. Caller-configurable, not
    hard-coded."""
    table = _table("expiry_weekday")
    raw = table.get(underlying, table["DEFAULT"])
    weekday = int(str(raw))
    if weekday < 0 or weekday > 4:
        raise ValueError(f"expiry weekday for {underlying} must be 0..4, got {weekday}")
    return weekday
