"""Quotes, positions, pending orders and account history reported by the bridge (docs/29
section 10). Quotes, positions and orders are snapshots replaced on each check-in; deals are
written once per ticket and never changed. All times are UTC milliseconds."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import as_utc
from app.db.models import Mt5Connection, Mt5Deal
from app.mt5 import clean, symbols

DEALS_CHUNK_MAX = 500
SNAPSHOT_MAX = 1000
DEALS_TOTAL_MAX = 100_000_000
ASK_DEALS_AGAIN_AFTER = timedelta(minutes=5)


@dataclass(frozen=True)
class Snapshots:
    """What a check-in carries, checked. None means the body left that part out."""

    quotes: dict[str, dict[str, Any]] | None
    positions: list[dict[str, Any]] | None
    orders: list[dict[str, Any]] | None


def check_snapshots(
    quotes: list[Any] | None, positions: list[Any] | None, orders: list[Any] | None
) -> Snapshots:
    if quotes is not None and len(quotes) > symbols.MAX_WATCH:
        raise ValidationError(f"at most {symbols.MAX_WATCH} quotes in one check-in")
    return Snapshots(
        quotes=None if quotes is None else clean.clean_quotes(quotes),
        positions=None if positions is None else clean.clean_positions(positions),
        orders=None if orders is None else clean.clean_orders(orders),
    )


def store_snapshots(db: Session, row: Mt5Connection, snap: Snapshots, now: datetime) -> None:
    """Replace what the check-in carries. A part left out of the body is left as it was, so an
    older bridge that does not send it changes nothing; an empty list means none are open."""
    if snap.quotes is not None:
        watched = set(symbols.watch_names(db, row))
        row.quotes_json = {
            name: {**quote, "received_at": now.isoformat()}
            for name, quote in snap.quotes.items()
            if name in watched
        }
    if snap.positions is not None:
        row.positions_json = snap.positions
    if snap.orders is not None:
        row.orders_json = snap.orders
    if snap.positions is not None or snap.orders is not None:
        row.snapshot_at = now


def quotes_public(db: Session, row: Mt5Connection, now: datetime) -> list[dict[str, Any]]:
    """The watched symbols in watch order. A symbol with no price yet is listed with nulls."""
    held = row.quotes_json or {}
    # Ticks are stamped in broker server time: UTC plus the server's offset.
    now_ms = int(now.timestamp() * 1000) + (row.server_utc_offset_seconds or 0) * 1000
    out: list[dict[str, Any]] = []
    for name in symbols.watch_names(db, row):
        quote = held.get(name)
        if quote is None:
            out.append(
                dict.fromkeys(("bid", "ask", "time_msc", "digits", "age_ms")) | {"symbol": name}
            )
        else:
            fields = {k: quote[k] for k in ("symbol", "bid", "ask", "time_msc", "digits")}
            out.append(fields | {"age_ms": max(0, now_ms - quote["time_msc"])})
    return out


def snapshot_public(row: Mt5Connection, items: list[Any] | None) -> dict[str, Any]:
    return {
        "items": items or [],
        "updated_at": None if row.snapshot_at is None else as_utc(row.snapshot_at).isoformat(),
    }


# ------------------------------------------------------------------ deals


def deals_wanted(db: Session, row: Mt5Connection, now: datetime) -> int | None:
    """What the reply asks of the bridge: send deals from this time on (0 = all of them), or
    null. Asked only when the total the bridge reports differs from the deals stored, and only
    once per reported total (again after 5 minutes if still short), so nothing is requested
    while nothing is new. The overlap with stored deals is harmless: a ticket is stored once."""
    reported = row.deals_total
    if reported is None or reported == stored_deals(db, row):
        return None
    if row.deals_asked_total == reported and (
        row.deals_asked_at is not None and now - as_utc(row.deals_asked_at) < ASK_DEALS_AGAIN_AFTER
    ):
        return None
    row.deals_asked_total = reported
    row.deals_asked_at = now
    latest = db.scalar(select(func.max(Mt5Deal.time_msc)).where(Mt5Deal.connection_id == row.id))
    return int(latest or 0)


def stored_deals(db: Session, row: Mt5Connection) -> int:
    return int(
        db.scalar(select(func.count(Mt5Deal.id)).where(Mt5Deal.connection_id == row.id)) or 0
    )


def store_deals(db: Session, row: Mt5Connection, raw: list[Any]) -> dict[str, int]:
    """Idempotent on ticket: a deal already stored is skipped and never changed."""
    deals = {d["ticket"]: d for d in (clean.clean_deal(r) for r in raw)}
    held = set(
        db.scalars(
            select(Mt5Deal.ticket).where(
                Mt5Deal.connection_id == row.id, Mt5Deal.ticket.in_(list(deals))
            )
        )
    )
    fresh = [d for ticket, d in deals.items() if ticket not in held]
    db.add_all(
        Mt5Deal(
            connection_id=row.id,
            ticket=d["ticket"],
            order_ticket=d["order"],
            position_id=d["position_id"],
            symbol=d["symbol"],
            type=d["type"],
            entry=d["entry"],
            volume=d["volume"],
            price=d["price"],
            commission=d["commission"],
            swap=d["swap"],
            profit=d["profit"],
            time_msc=d["time_msc"],
            magic=d["magic"],
            comment=d["comment"],
        )
        for d in fresh
    )
    db.commit()
    return {"received": len(raw), "stored": len(fresh)}


def deal_public(d: Mt5Deal) -> dict[str, Any]:
    return {
        "ticket": d.ticket,
        "order": d.order_ticket,
        "position_id": d.position_id,
        "symbol": d.symbol,
        "type": d.type,
        "entry": d.entry,
        "volume": clean.show(d.volume),
        "price": clean.show(d.price),
        "commission": clean.show(d.commission),
        "swap": clean.show(d.swap),
        "profit": clean.show(d.profit),
        "time_msc": d.time_msc,
        "magic": d.magic,
        "comment": d.comment,
    }


def list_deals(
    db: Session,
    row: Mt5Connection,
    *,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    stmt = select(Mt5Deal).where(Mt5Deal.connection_id == row.id)
    if start is not None and end is not None and start >= end:
        raise ValidationError("from must be earlier than to")
    if start is not None:
        stmt = stmt.where(Mt5Deal.time_msc >= int(as_utc(start).timestamp() * 1000))
    if end is not None:
        stmt = stmt.where(Mt5Deal.time_msc <= int(as_utc(end).timestamp() * 1000))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(Mt5Deal.time_msc.desc(), Mt5Deal.ticket.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [deal_public(d) for d in rows], "total": total}
