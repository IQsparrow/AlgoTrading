"""Placeholder F&O charge, margin, lot, and expiry settings (D56).

These numbers are NOT an official NSE, SEBI, or broker schedule. They exist so the engine can
itemize charges and size lots. Every consumer must surface `status` and `caveat`. Verify each
figure against the exchange circular and the broker charge sheet before relying on any P&L.
Changing a verified rate means a new model id, never an in-place edit of a model that has already
been stored on a run.
"""

from __future__ import annotations

import copy
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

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
    # Equity intraday (MIS) charges, the `in_equity_intraday_v1` model (D38).
    "equity_intraday": {
        "brokerage_rate": "0.0003",
        "brokerage_cap": "20",
        "stt_sell_rate": "0.00025",
        "exchange_rate": "0.0000297",
        "sebi_rate": "0.000001",
        "stamp_buy_rate": "0.00003",
        "gst_rate": "0.18",
    },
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


_BUILTIN: dict[str, object] = copy.deepcopy(FNO_RATES)

# What an owner may change through a rate set (D97). Everything else in FNO_RATES shapes the
# synthetic data and the contract calendar, so it stays in code.
FRACTION_KEYS: tuple[tuple[str, str], ...] = (
    ("stt_fut_sell", "STT on futures, sell side (fraction of contract value)"),
    ("stt_opt_sell_premium", "STT on options, sell side (fraction of premium)"),
    ("stt_opt_exercise_intrinsic", "STT on exercised options (fraction of intrinsic value)"),
    ("exchange_fut", "Exchange transaction charge, futures (fraction)"),
    ("exchange_opt", "Exchange transaction charge, options (fraction of premium)"),
    ("sebi", "SEBI turnover fee (fraction)"),
    ("stamp_buy_fut", "Stamp duty on futures, buy side (fraction)"),
    ("stamp_buy_opt", "Stamp duty on options, buy side (fraction)"),
    ("gst", "GST on brokerage, exchange and SEBI charges (fraction)"),
)
AMOUNT_KEYS: tuple[tuple[str, str], ...] = (
    ("brokerage_flat_inr", "F&O brokerage per order (INR)"),
    ("brokerage_cap_inr", "F&O brokerage cap per order (INR)"),
)
EQUITY_FRACTION_KEYS: tuple[tuple[str, str], ...] = (
    ("brokerage_rate", "Equity intraday brokerage (fraction of turnover)"),
    ("stt_sell_rate", "Equity intraday STT, sell side (fraction)"),
    ("exchange_rate", "Equity exchange transaction charge (fraction)"),
    ("sebi_rate", "Equity SEBI turnover fee (fraction)"),
    ("stamp_buy_rate", "Equity stamp duty, buy side (fraction)"),
    ("gst_rate", "Equity GST on brokerage, exchange and SEBI charges (fraction)"),
)
EQUITY_AMOUNT_KEYS: tuple[tuple[str, str], ...] = (
    ("brokerage_cap", "Equity intraday brokerage cap per order (INR)"),
)
MAX_AMOUNT = Decimal("100000")
REVIEWED = "REVIEWED"
REVIEWED_CAVEAT = (
    "Rates were entered and marked as reviewed by the server owner. They are still estimates: "
    "check them against the current exchange and broker schedules."
)


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool | float):
        return None  # floats are refused: pass a string (Decimal money rule)
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _check(
    values: dict[str, Any],
    fractions: tuple[tuple[str, str], ...],
    amounts: tuple[tuple[str, str], ...],
    prefix: str,
    problems: list[str],
) -> None:
    known = {k for k, _ in fractions} | {k for k, _ in amounts}
    for key in sorted(set(values) - known):
        problems.append(f"{prefix}{key}: not an editable rate")
    for key, _ in fractions:
        if key in values:
            number = _decimal(values[key])
            if number is None or not Decimal(0) <= number <= Decimal(1):
                problems.append(f"{prefix}{key}: must be a fraction from 0 to 1, as a string")
    for key, _ in amounts:
        if key in values:
            number = _decimal(values[key])
            if number is None or not Decimal(0) <= number <= MAX_AMOUNT:
                problems.append(f"{prefix}{key}: must be an amount from 0 to {MAX_AMOUNT}")


def rate_set_problems(values: dict[str, Any]) -> list[str]:
    """Why a rate set's values are not acceptable. An empty list means they are."""
    problems: list[str] = []
    top = {k: v for k, v in values.items() if k not in ("margin_pct", "equity_intraday")}
    _check(top, FRACTION_KEYS, AMOUNT_KEYS, "", problems)
    equity = values.get("equity_intraday", {})
    if not isinstance(equity, dict):
        problems.append("equity_intraday: must be a map")
    else:
        _check(equity, EQUITY_FRACTION_KEYS, EQUITY_AMOUNT_KEYS, "equity_intraday.", problems)
    margin = values.get("margin_pct")
    if margin is not None:
        if not isinstance(margin, dict) or "DEFAULT" not in margin:
            problems.append("margin_pct: must be a map with a DEFAULT entry")
        else:
            for name, raw in margin.items():
                number = _decimal(raw)
                ok_name = isinstance(name, str) and 0 < len(name) <= 32 and name == name.upper()
                if not ok_name:
                    problems.append(f"margin_pct.{name}: underlying names are upper case")
                if number is None or not Decimal(0) < number <= Decimal(1):
                    problems.append(f"margin_pct.{name}: must be a fraction above 0, up to 1")
    return problems


def editable_values(source: dict[str, object] | None = None) -> dict[str, Any]:
    """The editable part of the rates in force (or of `source`), as plain strings."""
    data = FNO_RATES if source is None else source
    out: dict[str, Any] = {k: str(data[k]) for k, _ in (*FRACTION_KEYS, *AMOUNT_KEYS)}
    equity = data["equity_intraday"]
    margin = data["margin_pct"]
    assert isinstance(equity, dict) and isinstance(margin, dict)
    out["equity_intraday"] = {k: str(v) for k, v in equity.items()}
    out["margin_pct"] = {k: str(v) for k, v in margin.items()}
    return out


def builtin_values() -> dict[str, Any]:
    return editable_values(_BUILTIN)


def apply_rate_set(
    values: dict[str, Any] | None,
    *,
    version: int | None = None,
    label: str = "",
    as_of: str | None = None,
    reviewed: bool = False,
) -> None:
    """Put a rate set in force for this process, or the built-in placeholders with `None`.

    `FNO_RATES` is changed in place so every reader sees the new rates at once. One backend
    process serves the app (D80), so there is one set of rates in force at a time."""
    fresh = copy.deepcopy(_BUILTIN)
    if values is not None:
        problems = rate_set_problems(values)
        if problems:
            raise ValueError("; ".join(problems))
        for key, value in values.items():
            if key == "equity_intraday":
                table = fresh["equity_intraday"]
                assert isinstance(table, dict)
                table.update({k: str(v) for k, v in value.items()})
            elif key == "margin_pct":
                fresh["margin_pct"] = {k: str(v) for k, v in value.items()}
            else:
                fresh[key] = str(value)
        fresh["rates_as_of"] = as_of or RATES_AS_OF.isoformat()
        fresh["status"] = REVIEWED if reviewed else RATES_STATUS
        fresh["caveat"] = REVIEWED_CAVEAT if reviewed else RATES_CAVEAT
        fresh["rate_set"] = {"version": version, "label": label}
    FNO_RATES.clear()
    FNO_RATES.update(fresh)


def rates_meta() -> dict[str, Any]:
    """Which rates are in force and how far they can be trusted. Shown wherever costs are."""
    rate_set = FNO_RATES.get("rate_set")
    return {
        "rates_as_of": str(FNO_RATES["rates_as_of"]),
        "status": str(FNO_RATES["status"]),
        "caveat": str(FNO_RATES["caveat"]),
        "rate_set": rate_set if isinstance(rate_set, dict) else None,
    }


def rate_set_tag() -> str:
    """"" for the built-in placeholders, else a short tag stored with every cost and margin
    model so a result shows which rates produced it."""
    rate_set = FNO_RATES.get("rate_set")
    if not isinstance(rate_set, dict):
        return ""
    return f"v{rate_set['version']} {rate_set['label']}".strip()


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
