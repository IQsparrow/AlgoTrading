"""MT5 connections and the bridge check-in (docs/29 steps 0 to 2).

The bridge reports account facts, prices, positions and pending orders about four times a second,
and the app shows them. Orders (step 2) are queued by `app.mt5.orders` and only on a demo account
with the server switch on (docs/29 section 2, rule 1); `orders_allowed` says whether one could be.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import (
    Mt5Approval,
    Mt5BotEvent,
    Mt5Connection,
    Mt5Deal,
    Mt5Decision,
    Mt5Deployment,
    Mt5HistoryRequest,
    Mt5Order,
    Mt5Symbol,
    Mt5Watch,
    User,
)
from app.mt5 import account_data, bars, clean, history, limits, risk, symbols
from app.mt5 import orders as order_flow

ONLINE_WITHIN = timedelta(seconds=10)
MIN_INTERVAL = timedelta(milliseconds=150)  # a bridge calling faster than this is refused
MAX_CONNECTIONS = 5
TRADE_MODES = ("demo", "contest", "real")
MARGIN_MODES = ("netting", "exchange", "hedging")  # netting and exchange: one position per symbol
DEMO = "demo"
MAX_OFFSET_SECONDS = 14 * 3600
UNKNOWN_TOKENS = (10, 60.0)  # this many unknown tokens from one client in this many seconds: 429
RESULTS_LIMIT = (30, 10.0)  # order results a connection may send in this many seconds
NOTE_OFF = "Orders are switched off on the server (MT5_ORDERS_ENABLED is not true)."
NOTE_NEVER = "Waiting for the bridge's first check-in."
NOTE_OFFLINE = "The bridge is offline. No order can be queued."
NOTE_KILL = "The kill switch is on. New orders are refused; closing and cancelling still work."
NOTE_ON = "Orders are carried out on this demo account, after the app's risk checks."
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
    deployments = select(Mt5Deployment.id).where(Mt5Deployment.connection_id == row.id)
    for bot_model in (Mt5Approval, Mt5BotEvent, Mt5Decision):
        db.execute(delete(bot_model).where(bot_model.deployment_id.in_(deployments)))
    db.execute(delete(Mt5Approval).where(Mt5Approval.connection_id == row.id))
    db.execute(delete(Mt5Deployment).where(Mt5Deployment.connection_id == row.id))
    for model in (Mt5Symbol, Mt5Watch, Mt5Deal, Mt5HistoryRequest, Mt5Order):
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
    if raw.get("margin_mode") is not None:  # bridge 0.4.0 and later
        if raw["margin_mode"] not in MARGIN_MODES:
            raise ValidationError(f"account.margin_mode must be one of {', '.join(MARGIN_MODES)}")
        out["margin_mode"] = raw["margin_mode"]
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


def clean_trading(raw: dict[str, Any]) -> dict[str, Any]:
    """What the bridge says about its own trading inputs (version 0.3.0 and later)."""
    if not isinstance(raw.get("allowed"), bool):
        raise ValidationError("trading.allowed must be true or false")
    return {
        "allowed": raw["allowed"],
        "max_lots_per_order": clean.positive(
            clean.amount(raw.get("max_lots_per_order"), "trading.max_lots_per_order"),
            "trading.max_lots_per_order",
        ),
        "max_open_positions": clean.whole(
            raw.get("max_open_positions"), "trading.max_open_positions", 0, 1000
        ),
        "done": clean.whole(raw.get("done", 0), "trading.done", 0, 10**9),
        "refused": clean.whole(raw.get("refused", 0), "trading.refused", 0, 10**9),
        "last": clean.text(raw.get("last", ""), "trading.last", 120),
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


def bridge_row(db: Session, token: str, client: str = "") -> Mt5Connection:
    """The connection a pairing token belongs to, or 401 without saying why. A client that keeps
    sending unknown tokens is slowed down with 429."""
    row = db.scalar(select(Mt5Connection).where(Mt5Connection.token_hash == hash_token(token)))
    if row is None:
        if not limits.hit(f"unknown:{client}", *UNKNOWN_TOKENS):
            raise BridgeTooFast("too many unknown tokens; slow down")
        raise BridgeUnknown("unknown bridge")
    return row


def allow_result(row: Mt5Connection) -> None:
    """Order results are limited per connection, as check-ins are."""
    if not limits.hit(f"results:{row.id}", *RESULTS_LIMIT):
        raise BridgeTooFast("the bridge is sending order results too often")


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
    trading: dict[str, Any] | None = None,
    now: datetime | None = None,
    client: str = "",
) -> Mt5Connection:
    """Store what the bridge reports. Nothing is taken on trust: every field is checked before
    anything is stored, so a refused report changes nothing."""
    moment = now or now_utc()
    row = bridge_row(db, token, client)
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
    new_trading = None if trading is None else clean_trading(trading)

    _check_bound_account(row, new_account)
    previous_seen = row.last_seen_at
    row.account_json = new_account
    row.terminal_json = new_terminal
    row.quote_json = new_quote
    row.bridge_version = version
    row.deals_total = total
    if new_trading is not None:
        row.trading_json = new_trading
    if offset is not None:
        row.server_utc_offset_seconds = offset
    risk.start_day(row, Decimal(new_account["balance"]), moment)
    account_data.store_snapshots(db, row, snapshots, moment)
    row.last_seen_at = moment
    db.commit()
    # Orders queued while the bridge was away are cancelled, never replayed; an order the bridge
    # never answered is settled from what this check-in shows.
    order_flow.cancel_queue_if_offline(db, row, previous_seen, moment)
    order_flow.settle_unknown(db, row, moment)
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
        "bars": bars.wanted(db, row),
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


def orders_status(row: Mt5Connection, now: datetime | None = None) -> tuple[bool, str]:
    """Whether an order could be queued now, and why not. True only when the server switch is on,
    the account is a demo account, the bridge is online and the kill switch is off."""
    demo = is_demo(row)
    if demo is None:
        return False, NOTE_NEVER
    if not demo:
        return False, REAL_NOTE
    if not get_settings().mt5_orders_enabled:
        return False, NOTE_OFF
    if state_of(row, now) != "online":
        return False, NOTE_OFFLINE
    if row.risk_kill_switch:
        return False, NOTE_KILL
    return True, NOTE_ON


def to_public(row: Mt5Connection, now: datetime | None = None) -> dict[str, Any]:
    demo = is_demo(row)
    allowed, note = orders_status(row, now)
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
        "orders_allowed": allowed,
        "orders_note": note,
        "orders_enabled": get_settings().mt5_orders_enabled,
        "bots_enabled": get_settings().mt5_bots_enabled,
        "kill_switch": row.risk_kill_switch,
        "bridge_trading": row.trading_json,
        "created_at": as_utc(row.created_at).isoformat(),
    }
