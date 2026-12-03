"""Risk settings for MT5 orders, one set per connection (docs/29 section 12, D115).

The app's checks are authoritative: no route, signal or AI text bypasses them. The settings live
on the connection row so that one row lock covers them together with the order counts."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any, cast

from sqlalchemy import CursorResult
from sqlalchemy import update as sa_update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.db.models import Mt5Connection, Mt5Order
from app.mt5 import clean, symbols

DEFAULT_MAX_LOTS_PER_ORDER = Decimal("0.10")
DEFAULT_MAX_OPEN_POSITIONS = 3
DEFAULT_MAX_TOTAL_LOTS = Decimal("0.30")
DEFAULT_LOSS_PERCENT = Decimal("2")  # of the balance at the first check-in of the UTC day
LOTS_CEILING = Decimal("1000")
POSITIONS_CEILING = 100
CENT = Decimal("0.01")


def start_day(row: Mt5Connection, balance: Decimal, moment: datetime) -> None:
    """The first check-in of a UTC day fixes the balance the daily loss limit is measured from."""
    today = moment.date()
    if row.day_start_date != today:
        row.day_start_date = today
        row.day_start_balance = balance


def effective_loss_limit(row: Mt5Connection) -> Decimal | None:
    """The limit in account currency: the one set, else 2% of the day's starting balance."""
    if row.risk_daily_loss_limit is not None:
        return row.risk_daily_loss_limit
    if row.day_start_balance is None:
        return None
    return (row.day_start_balance * DEFAULT_LOSS_PERCENT / 100).quantize(CENT, rounding=ROUND_DOWN)


def loss_today(row: Mt5Connection) -> Decimal | None:
    """What the account is down since the day began (balance at the start minus equity now),
    floating results included. Zero or negative means it is not down."""
    if row.day_start_balance is None or row.account_json is None:
        return None
    return row.day_start_balance - Decimal(row.account_json["equity"])


def allowed_symbols(db: Session, row: Mt5Connection) -> list[str]:
    """Symbols an order may be placed on: the list set, else the watch list."""
    if row.risk_allowed_symbols is not None:
        return list(row.risk_allowed_symbols)
    return symbols.watch_names(db, row)


def money(value: Decimal) -> str:
    """Account currency as a string with two places, never a float."""
    return format(value.quantize(CENT), "f")


def to_public(db: Session, row: Mt5Connection) -> dict[str, Any]:
    limit = effective_loss_limit(row)
    loss = loss_today(row)
    return {
        "max_lots_per_order": clean.show(row.risk_max_lots_per_order),
        "max_open_positions": row.risk_max_open_positions,
        "max_total_lots": clean.show(row.risk_max_total_lots),
        "daily_loss_limit": None
        if row.risk_daily_loss_limit is None
        else money(row.risk_daily_loss_limit),
        "effective_daily_loss_limit": None if limit is None else money(limit),
        "daily_loss_is_default": row.risk_daily_loss_limit is None,
        "day_start_balance": None
        if row.day_start_balance is None
        else money(row.day_start_balance),
        "loss_today": None if loss is None else money(max(loss, Decimal(0))),
        "require_stop": row.risk_require_stop,
        "kill_switch": row.risk_kill_switch,
        "allowed_symbols": None
        if row.risk_allowed_symbols is None
        else list(row.risk_allowed_symbols),
        "effective_allowed_symbols": allowed_symbols(db, row),
        "updated_at": None if row.risk_updated_at is None else row.risk_updated_at.isoformat(),
        "defaults": {
            "max_lots_per_order": str(DEFAULT_MAX_LOTS_PER_ORDER),
            "max_open_positions": DEFAULT_MAX_OPEN_POSITIONS,
            "max_total_lots": str(DEFAULT_MAX_TOTAL_LOTS),
            "daily_loss_percent": str(DEFAULT_LOSS_PERCENT),
        },
    }


def _amount(value: Any, name: str, ceiling: Decimal) -> Decimal:
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be a decimal string, not a number")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValidationError(f"{name} is not a number") from None
    if not number.is_finite() or number <= 0 or number > ceiling:
        raise ValidationError(f"{name} must be more than 0 and at most {ceiling}")
    return number


def update(
    db: Session, row: Mt5Connection, changes: dict[str, Any], now: datetime
) -> dict[str, Any]:
    """Apply the fields present in `changes`. A field that is left out stays as it is; `null` for
    the daily loss limit goes back to the default, and `null` for the symbols to the watch list."""
    staged: dict[str, Any] = {}
    if "max_lots_per_order" in changes:
        staged["risk_max_lots_per_order"] = _amount(
            changes["max_lots_per_order"], "max_lots_per_order", LOTS_CEILING
        )
    if "max_total_lots" in changes:
        staged["risk_max_total_lots"] = _amount(
            changes["max_total_lots"], "max_total_lots", LOTS_CEILING
        )
    if "max_open_positions" in changes:
        value = changes["max_open_positions"]
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 1 <= value <= POSITIONS_CEILING
        ):
            raise ValidationError(
                f"max_open_positions must be a whole number from 1 to {POSITIONS_CEILING}"
            )
        staged["risk_max_open_positions"] = value
    if "daily_loss_limit" in changes:
        raw = changes["daily_loss_limit"]
        staged["risk_daily_loss_limit"] = (
            None if raw is None else _amount(raw, "daily_loss_limit", Decimal("1000000000"))
        )
    for key in ("require_stop", "kill_switch"):
        if key in changes:
            if not isinstance(changes[key], bool):
                raise ValidationError(f"{key} must be true or false")
            staged[f"risk_{key}"] = changes[key]
    if "allowed_symbols" in changes:
        names = changes["allowed_symbols"]
        if names is None:
            staged["risk_allowed_symbols"] = None
        else:
            if not isinstance(names, list) or len(names) > 200:
                raise ValidationError("allowed_symbols must be a list of at most 200 names")
            unique = list(dict.fromkeys(clean.symbol_name(n, "allowed_symbols") for n in names))
            for name in unique:
                try:
                    found = symbols.get_symbol(db, row, name)
                except NotFoundError:
                    raise ValidationError(f"{name} is not a symbol of this connection") from None
                if not found.active:
                    raise ValidationError(f"{name} is not an active symbol")
            staged["risk_allowed_symbols"] = unique
    for key, value in staged.items():
        setattr(row, key, value)
    if staged:
        row.risk_updated_at = now
    if staged.get("risk_kill_switch") is True:
        cancel_queued_openings(db, row, "the kill switch was turned on", now)
    db.commit()
    return to_public(db, row)


def cancel_queued_openings(
    db: Session, row: Mt5Connection, why: str, now: datetime, source: str | None = None
) -> int:
    """Cancel every opening order of the connection (or of one source) that is still queued, with
    conditional updates in the caller's transaction. An order already handed out is not touched."""
    stmt = (
        sa_update(Mt5Order)
        .where(
            Mt5Order.connection_id == row.id,
            Mt5Order.status == "queued",
            Mt5Order.action.in_(("market", "limit", "stop")),
        )
        .values(status="cancelled", reason=why[:200], finished_at=now)
        .execution_options(synchronize_session=False)
    )
    if source is not None:
        stmt = stmt.where(Mt5Order.source == source)
    return int(cast(CursorResult[Any], db.execute(stmt)).rowcount)
