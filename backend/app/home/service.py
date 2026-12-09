"""The Home screen summary (docs/30 section 3.6, UX-1b): what is running, what is waiting, four
numbers, an equity curve and the automation list, for one market. Read only: nothing here
changes a row, places an order or calls the bridge.

Equity curves are built from stored facts only:
- India: deposits (ADJUST ledger rows) plus the net result of trades closed so far, at the end of
  each IST day. The cash ledger itself is not used as equity: a buy takes the full price out of
  cash, so cash dips on every entry. Today's point is the live equity, with open positions at
  their current marks.
- Forex (MT5): walked back from the balance the bridge last reported, taking off every deal
  (profit, swap and commission, deposits included) after each UTC day's end, so missing older
  deals cannot shift recent days. Today's point is the reported equity.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.money import money
from app.core.time import IST, as_utc, now_utc, to_ist
from app.db.models import (
    CashLedger,
    Instrument,
    Mt5Approval,
    Mt5Connection,
    Mt5Deal,
    Mt5Deployment,
    PaperDeployment,
    Position,
    Strategy,
    StrategyVersion,
    User,
)
from app.paper import service as paper

ZERO = Decimal("0")
DEFAULT_DAYS = 30


def _ist_day_end(day: date) -> datetime:
    return IST.localize(datetime(day.year, day.month, day.day) + timedelta(days=1)).astimezone(UTC)


def _utc_day_end(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)


def _days(last: date, count: int) -> list[date]:
    return [last - timedelta(days=count - 1 - i) for i in range(count)]


def _version_names(db: Session, version_ids: set[str]) -> dict[str, str]:
    if not version_ids:
        return {}
    rows = db.execute(
        select(StrategyVersion.id, StrategyVersion.version_int, Strategy.name)
        .join(Strategy, Strategy.id == StrategyVersion.strategy_id)
        .where(StrategyVersion.id.in_(version_ids))
    ).all()
    return {vid: f"{name} v{num}" for vid, num, name in rows}


# India ---------------------------------------------------------------------------------------


def india(
    db: Session, user: User, *, days: int = DEFAULT_DAYS, now: datetime | None = None
) -> dict[str, Any]:
    now = as_utc(now) if now is not None else now_utc()
    today = to_ist(now).date()
    accounts = [a for a in paper.list_accounts(db, user) if a.market == "IN"]
    ids = [a.id for a in accounts]

    equity = ZERO
    for a in accounts:
        equity += Decimal(paper.account_view(db, user, a.id)["equity"])
    open_positions = (
        db.scalar(
            select(func.count())
            .select_from(Position)
            .where(Position.account_id.in_(ids), Position.net_qty != 0)
        )
        if ids
        else 0
    ) or 0

    # Deposits over time, and every closed trade's net result at its exit.
    rows = (
        db.execute(
            select(CashLedger.account_id, CashLedger.amount, CashLedger.ts_utc)
            .where(CashLedger.account_id.in_(ids), CashLedger.entry_type == "ADJUST")
            .order_by(CashLedger.seq)
        ).all()
        if ids
        else []
    )
    # An account's opening deposit counts from the start: a deployment may replay bars from before
    # the account was made, so its trades can be older than the deposit row. Later deposits count
    # from their own time.
    opened: set[str] = set()
    deposits: list[tuple[Decimal, datetime | None]] = []
    for account_id, amount, ts in rows:
        deposits.append((amount, None if account_id not in opened else as_utc(ts)))
        opened.add(account_id)
    closed: list[tuple[datetime, Decimal]] = []
    for a in accounts:
        result = paper.closed_trades(db, user, a.id, limit=1_000_000)
        closed += [(as_utc(t.exit_ts), t.net) for t in result["trades"]]

    today_start = IST.localize(datetime(today.year, today.month, today.day)).astimezone(UTC)
    closed_today = sum((net for ts, net in closed if ts >= today_start), ZERO)

    points = []
    for day in _days(today, days):
        if day == today:
            value = equity
        else:
            end = _ist_day_end(day)
            value = sum((amt for amt, ts in deposits if ts is None or ts < end), ZERO) + sum(
                (net for ts, net in closed if ts < end), ZERO
            )
        points.append({"day": day.isoformat(), "value": str(money(value))})
    # The line starts at the first account or the first closed trade, whichever is earlier.
    starts = [as_utc(ts) for _, _, ts in rows[:1]] + [min((ts for ts, _ in closed), default=None)]
    known = [t for t in starts if t is not None]
    if known:
        start = to_ist(min(known)).date()
        points = [p for p in points if date.fromisoformat(p["day"]) >= start]
    else:
        points = []

    deps = (
        list(
            db.scalars(
                select(PaperDeployment)
                .where(PaperDeployment.account_id.in_(ids))
                .order_by(PaperDeployment.created_at)
            )
        )
        if ids
        else []
    )
    names = _version_names(db, {d.strategy_version_id for d in deps})
    symbols = (
        {
            row.id: row.symbol
            for row in db.scalars(
                select(Instrument).where(Instrument.id.in_({d.instrument_id for d in deps}))
            )
        }
        if deps
        else {}
    )
    account_names = {a.id: a.name for a in accounts}
    automation = [
        {
            "id": d.id,
            "name": names.get(d.strategy_version_id, "Strategy"),
            "symbol": symbols.get(d.instrument_id, ""),
            "where": account_names.get(d.account_id, ""),
            "mode": d.mode,
            "status": "running" if d.enabled else "paused",
            "has_position": (d.engine_state_json or {}).get("position") is not None,
        }
        for d in deps
    ]
    return {
        "market": "india",
        "as_of": now.isoformat(),
        "currency": "INR",
        "connected": None,
        "tiles": {
            "equity": str(money(equity)) if accounts else None,
            "closed_today": str(money(closed_today)) if accounts else None,
            "open_positions": open_positions,
            "running": sum(1 for d in deps if d.enabled),
        },
        "curve": {"basis": "closed_trades", "points": points},
        "automation": automation,
        "approvals_waiting": 0,
        "accounts": len(accounts),
    }


# Forex (MT5) ---------------------------------------------------------------------------------


def _pick_connection(db: Session, user: User, connection_id: str | None) -> Mt5Connection | None:
    from app.mt5 import service as mt5

    if connection_id:
        return mt5.get_connection(db, user, connection_id)  # 404 when not the user's
    return db.scalar(
        select(Mt5Connection)
        .where(Mt5Connection.user_id == user.id)
        .order_by(Mt5Connection.created_at)
        .limit(1)
    )


def forex(
    db: Session,
    user: User,
    *,
    connection_id: str | None = None,
    days: int = DEFAULT_DAYS,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = as_utc(now) if now is not None else now_utc()
    row = _pick_connection(db, user, connection_id)
    empty: dict[str, Any] = {
        "market": "forex",
        "as_of": now.isoformat(),
        "currency": None,
        "connection_id": None,
        "connected": False,
        "tiles": {
            "balance": None,
            "equity": None,
            "today": None,
            "open_positions": 0,
            "floating": None,
            "running": 0,
        },
        "curve": {"basis": "deals", "points": []},
        "automation": [],
        "approvals_waiting": 0,
    }
    if row is None:
        return empty

    account = row.account_json or {}
    balance = Decimal(account["balance"]) if account.get("balance") is not None else None
    equity = Decimal(account["equity"]) if account.get("equity") is not None else None
    positions = row.positions_json or []
    floating = sum(
        (Decimal(str(p.get("profit", "0"))) + Decimal(str(p.get("swap", "0"))) for p in positions),
        ZERO,
    )
    today = now.date()
    today_result = (
        equity - row.day_start_balance
        if equity is not None and row.day_start_balance is not None and row.day_start_date == today
        else None
    )

    points = []
    if balance is not None:
        since_ms = int(_utc_day_end(today - timedelta(days=days)).timestamp() * 1000)
        deals = db.execute(
            select(Mt5Deal.time_msc, Mt5Deal.profit, Mt5Deal.swap, Mt5Deal.commission).where(
                Mt5Deal.connection_id == row.id, Mt5Deal.time_msc >= since_ms
            )
        ).all()
        by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
        for ms, profit, swap, commission in deals:
            by_day[datetime.fromtimestamp(ms / 1000, UTC).date()] += profit + swap + commission
        for day in _days(today, days):
            if day == today:
                value = equity if equity is not None else balance
            else:
                after = sum((amt for d, amt in by_day.items() if d > day), ZERO)
                value = balance - after
            points.append({"day": day.isoformat(), "value": str(money(value))})
        first = db.scalar(select(func.min(Mt5Deal.time_msc)).where(Mt5Deal.connection_id == row.id))
        if first is not None:  # no line before the account's first stored deal
            start = datetime.fromtimestamp(first / 1000, UTC).date()
            points = [p for p in points if date.fromisoformat(p["day"]) >= start]

    bots = list(
        db.scalars(
            select(Mt5Deployment)
            .where(Mt5Deployment.connection_id == row.id)
            .order_by(Mt5Deployment.created_at)
        )
    )
    names = _version_names(db, {b.strategy_version_id for b in bots})
    waiting = (
        db.scalar(
            select(func.count())
            .select_from(Mt5Approval)
            .where(
                Mt5Approval.connection_id == row.id,
                Mt5Approval.status == "waiting",
                Mt5Approval.expires_at > now,
            )
        )
        or 0
    )
    return {
        **empty,
        "currency": account.get("currency"),
        "connection_id": row.id,
        "connection_label": row.label,
        "connected": row.last_seen_at is not None,
        "is_demo": None if not account else account.get("trade_mode") == "demo",
        "tiles": {
            "balance": None if balance is None else str(money(balance)),
            "equity": None if equity is None else str(money(equity)),
            "today": None if today_result is None else str(money(today_result)),
            "open_positions": len(positions),
            "floating": str(money(floating)) if positions else None,
            "running": sum(1 for b in bots if b.status == "running"),
        },
        "curve": {"basis": "deals", "points": points},
        "automation": [
            {
                "id": b.id,
                "name": b.label or names.get(b.strategy_version_id, "Bot"),
                "symbol": f"{b.symbol} · {b.timeframe}",
                "where": row.label,
                "mode": b.mode,
                "status": b.status,
                "has_position": None,  # the bot page knows; the summary does not ask the bridge
            }
            for b in bots
        ],
        "approvals_waiting": waiting,
    }
