"""Checks for everything the MT5 bridge reports (docs/29).

Nothing from the terminal is taken on trust. Money, prices and volumes arrive as decimal
strings and stay strings or Decimal; text is kept as plain text, cut to a safe length.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.errors import ValidationError

MAX_TEXT = 80
MAX_SYMBOL = 50
MAX_INT = 2**63 - 1
MAX_WHOLE_DIGITS = 13  # the money columns hold 14 digits before the point; nothing real is larger
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SIDES = ("buy", "sell")
ORDER_TYPES = (
    "buy_limit",
    "sell_limit",
    "buy_stop",
    "sell_stop",
    "buy_stop_limit",
    "sell_stop_limit",
)
DEAL_TYPES = (
    "buy",
    "sell",
    "balance",
    "credit",
    "charge",
    "correction",
    "bonus",
    "commission",
    "commission_daily",
    "commission_monthly",
    "commission_agent_daily",
    "commission_agent_monthly",
    "interest",
    "buy_canceled",
    "sell_canceled",
    "dividend",
    "dividend_franked",
    "tax",
    "other",
)
DEAL_ENTRIES = ("in", "out", "inout", "out_by")
_CLOCK = re.compile(r"^(\d{2}):(\d{2})$")


def text(value: Any, name: str, limit: int = MAX_TEXT) -> str:
    """Outside text: kept as plain text, cut to a safe length, control characters removed."""
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be text")
    return "".join(ch for ch in value if ch.isprintable())[:limit].strip()


def amount(value: Any, name: str) -> str:
    """Money, prices and volumes arrive as decimal strings, never floats."""
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be a decimal string, not a number")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValidationError(f"{name} is not a number") from None
    if not number.is_finite() or len(value) > 32:
        raise ValidationError(f"{name} is not a number")
    plain = format(number, "f")
    if len(plain.lstrip("-").split(".")[0]) > MAX_WHOLE_DIGITS:
        raise ValidationError(f"{name} is too large")
    return plain


def whole(value: Any, name: str, low: int = 0, high: int = MAX_INT) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValidationError(f"{name} must be a whole number from {low} to {high}")
    return value


def show(value: Decimal) -> str:
    """A stored Decimal as plain text without padding zeros."""
    return format(value.normalize(), "f")


def symbol_name(value: Any, name: str) -> str:
    """A broker's symbol name, exactly as sent. Never cut: a changed name is a different symbol."""
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_SYMBOL:
        raise ValidationError(f"{name} must be 1 to {MAX_SYMBOL} characters")
    if not all(ch.isprintable() for ch in value) or value != value.strip():
        raise ValidationError(f"{name} has characters that are not allowed")
    return value


def base_name(name: str) -> str:
    """The name cut at the first character that is not a letter or digit, upper-cased:
    XAUUSD.m -> XAUUSD. A leading run of such characters is skipped first (#US500 -> US500)."""
    start = 0
    while start < len(name) and not name[start].isalnum():
        start += 1
    end = start
    while end < len(name) and name[end].isalnum():
        end += 1
    return (name[start:end] or name).upper()


def positive(value: str, name: str) -> str:
    if Decimal(value) <= 0:
        raise ValidationError(f"{name} must be more than 0")
    return value


def not_negative(value: str, name: str) -> str:
    if Decimal(value) < 0:
        raise ValidationError(f"{name} must not be negative")
    return value


def a_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValidationError(f"{name} must be an object")
    return value


def clean_quote(raw: dict[str, Any]) -> dict[str, Any]:
    digits = whole(raw.get("digits"), "quote.digits", 0, 8)
    time_msc = whole(raw.get("time_msc"), "quote.time_msc")
    symbol = symbol_name(raw.get("symbol"), "quote.symbol")
    bid, ask = amount(raw.get("bid"), "quote.bid"), amount(raw.get("ask"), "quote.ask")
    if Decimal(bid) <= 0 or Decimal(ask) < Decimal(bid):
        raise ValidationError("quote must have a positive bid and an ask at or above it")
    return {"symbol": symbol, "bid": bid, "ask": ask, "time_msc": time_msc, "digits": digits}


def clean_position(raw: Any) -> dict[str, Any]:
    raw = a_dict(raw, "position")
    side = raw.get("side")
    if side not in SIDES:
        raise ValidationError("position.side must be buy or sell")
    return {
        "ticket": whole(raw.get("ticket"), "position.ticket"),
        "symbol": symbol_name(raw.get("symbol"), "position.symbol"),
        "side": side,
        "volume": positive(amount(raw.get("volume"), "position.volume"), "position.volume"),
        "price_open": amount(raw.get("price_open"), "position.price_open"),
        "sl": amount(raw.get("sl"), "position.sl"),
        "tp": amount(raw.get("tp"), "position.tp"),
        "price_current": amount(raw.get("price_current"), "position.price_current"),
        "swap": amount(raw.get("swap"), "position.swap"),
        "profit": amount(raw.get("profit"), "position.profit"),
        "time_msc": whole(raw.get("time_msc"), "position.time_msc"),
        "magic": whole(raw.get("magic"), "position.magic"),
        "comment": text(raw.get("comment", ""), "position.comment"),
    }


def clean_order(raw: Any) -> dict[str, Any]:
    raw = a_dict(raw, "order")
    kind = raw.get("type")
    if kind not in ORDER_TYPES:
        raise ValidationError(f"order.type must be one of {', '.join(ORDER_TYPES)}")
    return {
        "ticket": whole(raw.get("ticket"), "order.ticket"),
        "symbol": symbol_name(raw.get("symbol"), "order.symbol"),
        "type": kind,
        "volume": positive(amount(raw.get("volume"), "order.volume"), "order.volume"),
        "price": amount(raw.get("price"), "order.price"),
        "sl": amount(raw.get("sl"), "order.sl"),
        "tp": amount(raw.get("tp"), "order.tp"),
        "time_setup_msc": whole(raw.get("time_setup_msc"), "order.time_setup_msc"),
        "expiration": whole(raw.get("expiration"), "order.expiration"),  # ms UTC, 0 = none
        "magic": whole(raw.get("magic"), "order.magic"),
        "comment": text(raw.get("comment", ""), "order.comment"),
    }


def _unique(rows: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    tickets = [r["ticket"] for r in rows]
    if len(set(tickets)) != len(tickets):
        raise ValidationError(f"{name} has the same ticket twice")
    return rows


def clean_positions(raw: Any) -> list[dict[str, Any]]:
    return _unique([clean_position(r) for r in raw], "positions")


def clean_orders(raw: Any) -> list[dict[str, Any]]:
    return _unique([clean_order(r) for r in raw], "orders")


def clean_quotes(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in raw:
        quote = clean_quote(a_dict(item, "quote"))
        out[quote["symbol"]] = quote
    return out


# ------------------------------------------------------------------ symbols


def clean_sessions(raw: Any) -> dict[str, list[list[str]]]:
    raw = a_dict(raw, "sessions")
    unknown = sorted(set(raw) - set(DAYS))
    if unknown:
        raise ValidationError(f"sessions has unknown days: {', '.join(unknown)[:60]}")
    out: dict[str, list[list[str]]] = {}
    for day in DAYS:
        ranges = raw.get(day, [])
        if not isinstance(ranges, list) or len(ranges) > 10:
            raise ValidationError(f"sessions.{day} must be a list of at most 10 ranges")
        out[day] = [_range(item, day) for item in ranges]
    return out


def _clock(value: Any, day: str, *, end: bool) -> str:
    found = _CLOCK.match(value) if isinstance(value, str) else None
    if found is None:
        raise ValidationError(f"sessions.{day} times must look like HH:MM")
    hour, minute = int(found.group(1)), int(found.group(2))
    if minute > 59 or hour > 24 or (hour == 24 and (minute != 0 or not end)):
        raise ValidationError(f"sessions.{day} has a time that does not exist")
    return str(value)


def _range(item: Any, day: str) -> list[str]:
    if not isinstance(item, list) or len(item) != 2:
        raise ValidationError(f"sessions.{day} ranges must be [start, end]")
    return [_clock(item[0], day, end=False), _clock(item[1], day, end=True)]


def clean_symbol(raw: Any) -> dict[str, Any]:
    raw = a_dict(raw, "symbol")
    name = symbol_name(raw.get("name"), "symbol.name")
    volume_min = positive(amount(raw.get("volume_min"), "volume_min"), "volume_min")
    volume_max = amount(raw.get("volume_max"), "volume_max")
    if Decimal(volume_max) < Decimal(volume_min):
        raise ValidationError("volume_max must not be below volume_min")
    return {
        "name": name,
        "base_name": base_name(name),
        "path": text(raw.get("path", ""), "path", 200),
        "description": text(raw.get("description", ""), "description", 200),
        "digits": whole(raw.get("digits"), "digits", 0, 10),
        "point": positive(amount(raw.get("point"), "point"), "point"),
        "contract_size": not_negative(
            amount(raw.get("contract_size"), "contract_size"), "contract_size"
        ),
        "tick_size": not_negative(amount(raw.get("tick_size"), "tick_size"), "tick_size"),
        "tick_value": amount(raw.get("tick_value"), "tick_value"),
        "volume_min": volume_min,
        "volume_max": volume_max,
        "volume_step": positive(amount(raw.get("volume_step"), "volume_step"), "volume_step"),
        "currency_base": text(raw.get("currency_base", ""), "currency_base", 16),
        "currency_profit": text(raw.get("currency_profit", ""), "currency_profit", 16),
        "currency_margin": text(raw.get("currency_margin", ""), "currency_margin", 16),
        "trade_mode": whole(raw.get("trade_mode"), "trade_mode", 0, 1000),
        "calc_mode": whole(raw.get("calc_mode"), "calc_mode", 0, 1000),
        "swap_mode": whole(raw.get("swap_mode"), "swap_mode", 0, 1000),
        "swap_long": amount(raw.get("swap_long"), "swap_long"),
        "swap_short": amount(raw.get("swap_short"), "swap_short"),
        "stops_level": whole(raw.get("stops_level"), "stops_level", 0, 10_000_000),
        "sessions": clean_sessions(raw.get("sessions", {})),
    }


# ------------------------------------------------------------------ deals and bars


def clean_deal(raw: Any) -> dict[str, Any]:
    raw = a_dict(raw, "deal")
    kind, entry = raw.get("type"), raw.get("entry")
    if kind not in DEAL_TYPES:
        raise ValidationError("deal.type is not a known deal type")
    if entry not in DEAL_ENTRIES:
        raise ValidationError(f"deal.entry must be one of {', '.join(DEAL_ENTRIES)}")
    symbol = raw.get("symbol", "")
    return {
        "ticket": whole(raw.get("ticket"), "deal.ticket"),
        "order": whole(raw.get("order"), "deal.order"),
        "position_id": whole(raw.get("position_id"), "deal.position_id"),
        "symbol": symbol_name(symbol, "deal.symbol") if symbol != "" else "",
        "type": kind,
        "entry": entry,
        "volume": not_negative(amount(raw.get("volume"), "deal.volume"), "deal.volume"),
        "price": not_negative(amount(raw.get("price"), "deal.price"), "deal.price"),
        "commission": amount(raw.get("commission"), "deal.commission"),
        "swap": amount(raw.get("swap"), "deal.swap"),
        "profit": amount(raw.get("profit"), "deal.profit"),
        "time_msc": whole(raw.get("time_msc"), "deal.time_msc"),
        "magic": whole(raw.get("magic"), "deal.magic"),
        "comment": text(raw.get("comment", ""), "deal.comment"),
    }


@dataclass(frozen=True)
class Bar:
    """A closed bar as MT5 reports it: bid prices, spread in points, opening time in UTC."""

    time: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    tick_volume: int
    spread: int


def clean_bar(raw: Any) -> Bar:
    raw = a_dict(raw, "bar")
    prices = {k: Decimal(amount(raw.get(k), f"bar.{k}")) for k in ("open", "high", "low", "close")}
    if min(prices.values()) <= 0:
        raise ValidationError("bar prices must be more than 0")
    if prices["high"] < max(prices["open"], prices["close"], prices["low"]) or prices["low"] > min(
        prices["open"], prices["close"]
    ):
        raise ValidationError("bar high and low do not contain its open and close")
    return Bar(
        time=whole(raw.get("time"), "bar.time"),
        open=prices["open"],
        high=prices["high"],
        low=prices["low"],
        close=prices["close"],
        tick_volume=whole(raw.get("tick_volume"), "bar.tick_volume"),
        spread=whole(raw.get("spread"), "bar.spread", 0, 10_000_000),
    )
