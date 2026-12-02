"""MT5 connections and the bridge check-in (docs/29 steps 0 and 1).

The bridge reports account facts, prices, positions and pending orders about twice a second,
and the app shows them. This step only reads: no order is ever queued, and `orders_allowed`
(docs/29 section 2, rule 1) stays false.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import (
    Mt5Connection,
    Mt5Deal,
    Mt5HistoryRequest,
    Mt5Symbol,
    Mt5Watch,
    User,
)
from app.mt5 import account_data, clean, history, symbols

ONLINE_WITHIN = timedelta(seconds=10)
MIN_INTERVAL = timedelta(milliseconds=150)  # a bridge calling faster than this is refused
MAX_CONNECTIONS = 5
TRADE_MODES = ("demo", "contest", "real")
DEMO = "demo"
MAX_OFFSET_SECONDS = 14 * 3600
ORDERS_NOTE = "This step only reads from the account. No order can be sent (docs/29)."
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


class AccountMismatch(AppError):
    """The terminal is logged in to another account than the one this connection is bound to."""

    code = "MT5_ACCOUNT_MISMATCH"
    http_status = 409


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
    row = get_connection(db, user, connection_id)
    history.clear_series(db, row)
    for model in (Mt5Symbol, Mt5Watch, Mt5Deal, Mt5HistoryRequest):
        db.execute(delete(model).where(model.connection_id == row.id))
    db.delete(row)
    db.commit()


# ------------------------------------------------------------------ what the bridge reports


def clean_account(raw: dict[str, Any]) -> dict[str, Any]:
    mode = raw.get("trade_mode")
    if mode not in TRADE_MODES:
        raise ValidationError(f"account.trade_mode must be one of {', '.join(TRADE_MODES)}")
    leverage = raw.get("leverage")
    if isinstance(leverage, bool) or not isinstance(leverage, int) or not 1 <= leverage <= 10000:
        raise ValidationError("account.leverage must be a whole number")
    currency = clean.text(raw.get("currency"), "account.currency").upper()
    if not (len(currency) == 3 and currency.isalpha()):
        raise ValidationError("account.currency must be a 3-letter code")
    login = clean.text(raw.get("login"), "account.login")
    if not login.isdigit():
        raise ValidationError("account.login must be digits")
    out = {
        "login": login,
        "server": clean.text(raw.get("server"), "account.server"),
        "name": clean.text(raw.get("name", ""), "account.name"),
        "currency": currency,
        "trade_mode": mode,
        "leverage": leverage,
        "balance": clean.amount(raw.get("balance"), "account.balance"),
        "equity": clean.amount(raw.get("equity"), "account.equity"),
    }
    for key in ("margin", "margin_free", "margin_level"):  # optional: older bridges omit them
        if raw.get(key) is not None:
            out[key] = clean.amount(raw[key], f"account.{key}")
    return out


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
        "company": clean.text(raw.get("company", ""), "terminal.company"),
    }


def _check_bound_account(row: Mt5Connection, new: dict[str, Any]) -> None:
    """A connection belongs to the first account (login and server) that checked in. Another
    account is refused and nothing is changed or deleted; deleting the connection is the only
    way to remove its data."""
    old = row.account_json
    if old is not None and (old.get("login"), old.get("server")) != (new["login"], new["server"]):
        raise AccountMismatch(
            f"this connection belongs to account {old.get('login')} on {old.get('server')}; "
            "create a new connection",
            details={"login": old.get("login"), "server": old.get("server")},
        )


def bridge_row(db: Session, token: str) -> Mt5Connection:
    """The connection a pairing token belongs to, or 401 without saying why."""
    row = db.scalar(select(Mt5Connection).where(Mt5Connection.token_hash == hash_token(token)))
    if row is None:
        raise BridgeUnknown("unknown bridge")
    return row


def check_in(
    db: Session,
    token: str,
    *,
    bridge_version: str,
    terminal: dict[str, Any],
    account: dict[str, Any],
    quote: dict[str, Any] | None,
    server_utc_offset_seconds: int | None = None,
    quotes: list[Any] | None = None,
    positions: list[Any] | None = None,
    orders: list[Any] | None = None,
    deals_total: int | None = None,
    now: datetime | None = None,
) -> Mt5Connection:
    """Store what the bridge reports. Nothing is taken on trust: every field is checked before
    anything is stored, so a refused report changes nothing."""
    moment = now or now_utc()
    row = bridge_row(db, token)
    if row.last_seen_at is not None and moment - as_utc(row.last_seen_at) < MIN_INTERVAL:
        raise BridgeTooFast("the bridge is calling too often")
    new_account = clean_account(account)
    new_terminal = clean_terminal(terminal)
    new_quote = None if quote is None else clean.clean_quote(quote)
    version = clean.text(bridge_version, "bridge_version")[:16]
    offset = (
        None
        if server_utc_offset_seconds is None
        else clean.whole(
            server_utc_offset_seconds,
            "server_utc_offset_seconds",
            -MAX_OFFSET_SECONDS,
            MAX_OFFSET_SECONDS,
        )
    )
    snapshots = account_data.check_snapshots(quotes, positions, orders)
    total = (
        None
        if deals_total is None
        else clean.whole(deals_total, "deals_total", 0, account_data.DEALS_TOTAL_MAX)
    )

    _check_bound_account(row, new_account)
    row.account_json = new_account
    row.terminal_json = new_terminal
    row.quote_json = new_quote
    row.bridge_version = version
    row.deals_total = total
    if offset is not None:
        row.server_utc_offset_seconds = offset
    account_data.store_snapshots(db, row, snapshots, moment)
    row.last_seen_at = moment
    db.commit()
    return row


def want(db: Session, row: Mt5Connection, now: datetime) -> dict[str, Any]:
    """What the reply asks of the bridge next: the symbol list, the symbols to watch, at most
    one history request, and from when to send deals."""
    ask_symbols = symbols.wants_symbols(row, now)
    if ask_symbols:
        row.symbols_asked_at = now
    answer = {
        "symbols": ask_symbols,
        "watch": symbols.watch_names(db, row),
        "history": history.hand_out(db, row, now),
        "deals_from_msc": account_data.deals_wanted(db, row, now),
    }
    db.commit()
    return answer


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
        "server_utc_offset_seconds": row.server_utc_offset_seconds,
        "symbols_count": row.symbols_count,
        "symbols_synced_at": None
        if row.symbols_synced_at is None
        else as_utc(row.symbols_synced_at).isoformat(),
        "watch_count": row.watch_count,
        "deals_total": row.deals_total,
        "orders_allowed": False,
        "orders_note": REAL_NOTE if demo is False else ORDERS_NOTE,
        "created_at": as_utc(row.created_at).isoformat(),
    }
