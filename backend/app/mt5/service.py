"""MT5 connections and the bridge check-in (docs/29 step 0).

Step 0 proves the connection: the bridge reports account facts and one price about once a
second, and the app shows them. No order is ever queued here. Later steps add to this module;
the demo-only rule (docs/29 section 2, rule 1) is stated in `orders_allowed` from the start.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import Mt5Connection, User

ONLINE_WITHIN = timedelta(seconds=10)
MIN_INTERVAL = timedelta(milliseconds=150)  # a bridge calling faster than this is refused
MAX_CONNECTIONS = 5
MAX_TEXT = 80
TRADE_MODES = ("demo", "contest", "real")
DEMO = "demo"
ORDERS_NOTE = "Step 0 only proves the connection. No order can be sent yet (docs/29)."
REAL_NOTE = (
    "This is not a demo account. Orders will never be sent to it from this app "
    "until the owner changes that rule in docs/29."
)


class BridgeUnknown(AppError):
    """The token matches no connection. Says nothing about why."""

    code = "MT5_BRIDGE_UNKNOWN"
    http_status = 401


class BridgeTooFast(AppError):
    code = "MT5_BRIDGE_TOO_FAST"
    http_status = 429


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _label(db: Session, user: User, raw: str, exclude_id: str | None = None) -> str:
    label = raw.strip()
    if not label or len(label) > 64:
        raise ValidationError("label must be 1 to 64 characters")
    taken = db.scalar(
        select(Mt5Connection.id).where(
            Mt5Connection.user_id == user.id,
            Mt5Connection.label == label,
            Mt5Connection.id != (exclude_id or ""),
        )
    )
    if taken is not None:
        raise ValidationError("you already have a connection with this label")
    return label


def list_connections(db: Session, user: User) -> list[Mt5Connection]:
    return list(
        db.scalars(
            select(Mt5Connection)
            .where(Mt5Connection.user_id == user.id)
            .order_by(Mt5Connection.created_at)
        )
    )


def get_connection(db: Session, user: User, connection_id: str) -> Mt5Connection:
    row = db.get(Mt5Connection, connection_id)
    if row is None or row.user_id != user.id:
        raise NotFoundError("MT5 connection not found", details={"connection_id": connection_id})
    return row


def create_connection(db: Session, user: User, label: str) -> tuple[Mt5Connection, str]:
    """A new connection and its pairing token. The token is returned once; only its hash is
    stored."""
    if len(list_connections(db, user)) >= MAX_CONNECTIONS:
        raise ValidationError(f"at most {MAX_CONNECTIONS} MT5 connections")
    token = secrets.token_urlsafe(32)
    row = Mt5Connection(
        user_id=user.id, label=_label(db, user, label), token_hash=hash_token(token)
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, token


def rotate_token(db: Session, user: User, connection_id: str) -> str:
    row = get_connection(db, user, connection_id)
    token = secrets.token_urlsafe(32)
    row.token_hash = hash_token(token)
    db.commit()
    return token


def delete_connection(db: Session, user: User, connection_id: str) -> None:
    db.delete(get_connection(db, user, connection_id))
    db.commit()


# ------------------------------------------------------------------ what the bridge reports


def _text(value: Any, name: str) -> str:
    """Outside text: kept as plain text, cut to a safe length, control characters removed."""
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be text")
    return "".join(ch for ch in value if ch.isprintable())[:MAX_TEXT].strip()


def _amount(value: Any, name: str) -> str:
    """Money and prices arrive as decimal strings, never floats."""
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be a decimal string, not a number")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValidationError(f"{name} is not a number") from None
    if not number.is_finite() or len(value) > 32:
        raise ValidationError(f"{name} is not a number")
    return format(number, "f")


def clean_account(raw: dict[str, Any]) -> dict[str, Any]:
    mode = raw.get("trade_mode")
    if mode not in TRADE_MODES:
        raise ValidationError(f"account.trade_mode must be one of {', '.join(TRADE_MODES)}")
    leverage = raw.get("leverage")
    if isinstance(leverage, bool) or not isinstance(leverage, int) or not 1 <= leverage <= 10000:
        raise ValidationError("account.leverage must be a whole number")
    currency = _text(raw.get("currency"), "account.currency").upper()
    if not (len(currency) == 3 and currency.isalpha()):
        raise ValidationError("account.currency must be a 3-letter code")
    login = _text(raw.get("login"), "account.login")
    if not login.isdigit():
        raise ValidationError("account.login must be digits")
    return {
        "login": login,
        "server": _text(raw.get("server"), "account.server"),
        "name": _text(raw.get("name", ""), "account.name"),
        "currency": currency,
        "trade_mode": mode,
        "leverage": leverage,
        "balance": _amount(raw.get("balance"), "account.balance"),
        "equity": _amount(raw.get("equity"), "account.equity"),
    }


def clean_terminal(raw: dict[str, Any]) -> dict[str, Any]:
    build = raw.get("build")
    if isinstance(build, bool) or not isinstance(build, int) or not 0 <= build <= 10_000_000:
        raise ValidationError("terminal.build must be a whole number")
    for key in ("connected", "trade_allowed"):
        if not isinstance(raw.get(key), bool):
            raise ValidationError(f"terminal.{key} must be true or false")
    return {
        "build": build,
        "connected": raw["connected"],
        "trade_allowed": raw["trade_allowed"],
        "company": _text(raw.get("company", ""), "terminal.company"),
    }


def clean_quote(raw: dict[str, Any]) -> dict[str, Any]:
    digits = raw.get("digits")
    if isinstance(digits, bool) or not isinstance(digits, int) or not 0 <= digits <= 8:
        raise ValidationError("quote.digits must be a whole number from 0 to 8")
    time_msc = raw.get("time_msc")
    if isinstance(time_msc, bool) or not isinstance(time_msc, int) or time_msc < 0:
        raise ValidationError("quote.time_msc must be a whole number")
    symbol = _text(raw.get("symbol"), "quote.symbol")
    if not symbol:
        raise ValidationError("quote.symbol is required")
    bid, ask = _amount(raw.get("bid"), "quote.bid"), _amount(raw.get("ask"), "quote.ask")
    if Decimal(bid) <= 0 or Decimal(ask) < Decimal(bid):
        raise ValidationError("quote must have a positive bid and an ask at or above it")
    return {"symbol": symbol, "bid": bid, "ask": ask, "time_msc": time_msc, "digits": digits}


def check_in(
    db: Session,
    token: str,
    *,
    bridge_version: str,
    terminal: dict[str, Any],
    account: dict[str, Any],
    quote: dict[str, Any] | None,
    now: datetime | None = None,
) -> Mt5Connection:
    """Store what the bridge reports. Nothing is taken on trust: every field is checked."""
    moment = now or now_utc()
    row = db.scalar(select(Mt5Connection).where(Mt5Connection.token_hash == hash_token(token)))
    if row is None:
        raise BridgeUnknown("unknown bridge")
    if row.last_seen_at is not None and moment - as_utc(row.last_seen_at) < MIN_INTERVAL:
        raise BridgeTooFast("the bridge is calling too often")
    row.account_json = clean_account(account)
    row.terminal_json = clean_terminal(terminal)
    row.quote_json = None if quote is None else clean_quote(quote)
    row.bridge_version = _text(bridge_version, "bridge_version")[:16]
    row.last_seen_at = moment
    db.commit()
    return row


def state_of(row: Mt5Connection, now: datetime | None = None) -> str:
    if row.last_seen_at is None:
        return "never_seen"
    moment = now or now_utc()
    return "online" if moment - as_utc(row.last_seen_at) <= ONLINE_WITHIN else "offline"


def is_demo(row: Mt5Connection) -> bool | None:
    """True only for an account the bridge reported as demo. None before the first check-in."""
    if row.account_json is None:
        return None
    return row.account_json.get("trade_mode") == DEMO


def to_public(row: Mt5Connection, now: datetime | None = None) -> dict[str, Any]:
    demo = is_demo(row)
    return {
        "id": row.id,
        "label": row.label,
        "state": state_of(row, now),
        "last_seen_at": None if row.last_seen_at is None else as_utc(row.last_seen_at).isoformat(),
        "bridge_version": row.bridge_version,
        "is_demo": demo,
        "account": row.account_json,
        "terminal": row.terminal_json,
        "quote": row.quote_json,
        "orders_allowed": False,
        "orders_note": REAL_NOTE if demo is False else ORDERS_NOTE,
        "created_at": as_utc(row.created_at).isoformat(),
    }
