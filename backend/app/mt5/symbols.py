"""Broker symbols and the watch list (docs/29 section 10).

The bridge sends the symbol list in chunks, in order, and the app keeps it per connection. A
symbol missing from a complete set is marked inactive, never deleted. Names are the broker's
exact text; they are only ever used as values in queries, never to build one.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc
from app.db.models import Mt5Connection, Mt5Symbol, Mt5Watch
from app.mt5 import clean

CHUNK_MAX = 200
CHUNKS_MAX = 100
MAX_WATCH = 30
RESYNC_AFTER = timedelta(hours=24)
ASK_AGAIN_AFTER = timedelta(seconds=20)
_SETTINGS = (
    "base_name path description digits point contract_size tick_size tick_value volume_min "
    "volume_max volume_step currency_base currency_profit currency_margin trade_mode calc_mode "
    "swap_mode swap_long swap_short stops_level"
).split()


def wants_symbols(row: Mt5Connection, now: datetime) -> bool:
    """True when the reply should ask for the symbol list: first connect, a changed account, or
    once a day. A request that was not answered is repeated after 20 seconds."""
    if row.symbols_asked_at is not None and now - as_utc(row.symbols_asked_at) < ASK_AGAIN_AFTER:
        return False
    if row.symbols_synced_at is None:
        return True
    return now - as_utc(row.symbols_synced_at) >= RESYNC_AFTER


def receive_chunk(
    db: Session,
    row: Mt5Connection,
    *,
    chunk: int,
    chunks: int,
    symbols: list[Any],
    now: datetime,
) -> dict[str, Any]:
    """Store one chunk. Every symbol is checked first; one bad symbol refuses the whole chunk."""
    chunks = clean.whole(chunks, "chunks", 1, CHUNKS_MAX)
    chunk = clean.whole(chunk, "chunk", 0, chunks - 1)
    cleaned = [clean.clean_symbol(s) for s in symbols]
    names = [s["name"] for s in cleaned]
    if len(set(names)) != len(names):
        raise ValidationError("a symbol appears twice in the chunk")
    if chunk == 0:
        previous = None if row.symbols_stamp is None else as_utc(row.symbols_stamp)
        row.symbols_stamp = (
            now if previous is None or now > previous else previous + timedelta(microseconds=1)
        )
    elif row.symbols_stamp is None or chunk != row.symbols_next_chunk:
        raise ValidationError("symbol chunks must arrive in order, starting at chunk 0")
    stamp = as_utc(row.symbols_stamp)
    known = {
        s.name: s
        for s in db.scalars(
            select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name.in_(names))
        )
    }
    for item in cleaned:
        target = known.get(item["name"])
        if target is None:
            target = Mt5Symbol(connection_id=row.id, name=item["name"])
            db.add(target)
        for key in _SETTINGS:
            setattr(target, key, item[key])
        target.sessions_json = item["sessions"]
        target.active = True
        target.updated_at = stamp
    row.symbols_next_chunk = chunk + 1
    complete = chunk == chunks - 1
    if complete:
        db.flush()
        db.execute(
            update(Mt5Symbol)
            .where(
                Mt5Symbol.connection_id == row.id,
                Mt5Symbol.active.is_(True),
                Mt5Symbol.updated_at < stamp,
            )
            .values(active=False)
        )
        row.symbols_next_chunk = 0
        row.symbols_synced_at = now
        row.symbols_count = _count(db, row, active=True)
        _drop_inactive_watch(db, row)
    db.commit()
    return {"stored": len(cleaned), "complete": complete}


def _count(db: Session, row: Mt5Connection, *, active: bool | None) -> int:
    stmt = select(func.count(Mt5Symbol.id)).where(Mt5Symbol.connection_id == row.id)
    if active is not None:
        stmt = stmt.where(Mt5Symbol.active.is_(active))
    return int(db.scalar(stmt) or 0)


def mark_all_inactive(db: Session, row: Mt5Connection) -> None:
    """The account changed: the old list says nothing about the new one."""
    db.execute(update(Mt5Symbol).where(Mt5Symbol.connection_id == row.id).values(active=False))
    row.symbols_count = 0
    row.symbols_synced_at = None
    row.symbols_asked_at = None  # the new account is asked for its list at once
    row.symbols_next_chunk = 0


# ------------------------------------------------------------------ reading


def _group(path: str) -> str:
    return path.split("\\", 1)[0]


def to_public(s: Mt5Symbol) -> dict[str, Any]:
    return {
        "name": s.name,
        "base_name": s.base_name,
        "group": _group(s.path),
        "path": s.path,
        "description": s.description,
        "digits": s.digits,
        "point": clean.show(s.point),
        "contract_size": clean.show(s.contract_size),
        "tick_size": clean.show(s.tick_size),
        "tick_value": clean.show(s.tick_value),
        "volume_min": clean.show(s.volume_min),
        "volume_max": clean.show(s.volume_max),
        "volume_step": clean.show(s.volume_step),
        "currency_base": s.currency_base,
        "currency_profit": s.currency_profit,
        "currency_margin": s.currency_margin,
        "trade_mode": s.trade_mode,
        "calc_mode": s.calc_mode,
        "swap_mode": s.swap_mode,
        "swap_long": clean.show(s.swap_long),
        "swap_short": clean.show(s.swap_short),
        "stops_level": s.stops_level,
        "sessions": s.sessions_json,
        "active": s.active,
        "updated_at": as_utc(s.updated_at).isoformat(),
    }


def list_symbols(
    db: Session,
    row: Mt5Connection,
    *,
    search: str | None,
    group: str | None,
    active: bool | None,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    stmt = select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id)
    if search and search.strip():
        term = search.strip()
        stmt = stmt.where(
            Mt5Symbol.name.icontains(term, autoescape=True)
            | Mt5Symbol.base_name.icontains(term, autoescape=True)
            | Mt5Symbol.description.icontains(term, autoescape=True)
        )
    if group and group.strip():
        wanted = group.strip().rstrip("\\")
        stmt = stmt.where(
            func.lower(Mt5Symbol.path).startswith((wanted + "\\").lower(), autoescape=True)
            | (func.lower(Mt5Symbol.path) == wanted.lower())
        )
    if active is not None:
        stmt = stmt.where(Mt5Symbol.active.is_(active))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Mt5Symbol.name).limit(limit).offset(offset)).all()
    return {"items": [to_public(r) for r in rows], "total": total}


def get_symbol(db: Session, row: Mt5Connection, name: str) -> Mt5Symbol:
    found = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == name)
    )
    if found is None:
        raise NotFoundError("symbol not found", details={"symbol": name[: clean.MAX_SYMBOL]})
    return found


# ------------------------------------------------------------------ watch list


def watch_names(db: Session, row: Mt5Connection) -> list[str]:
    return list(
        db.scalars(
            select(Mt5Watch.symbol)
            .where(Mt5Watch.connection_id == row.id)
            .order_by(Mt5Watch.position)
        )
    )


def set_watch(db: Session, row: Mt5Connection, requested: list[str]) -> list[str]:
    """Replace the watch list. Each symbol must exist and be active; at most 30."""
    names = list(dict.fromkeys(clean.symbol_name(n, "symbols") for n in requested))
    if len(names) > MAX_WATCH:
        raise ValidationError(f"at most {MAX_WATCH} symbols can be watched")
    usable = set(
        db.scalars(
            select(Mt5Symbol.name).where(
                Mt5Symbol.connection_id == row.id,
                Mt5Symbol.active.is_(True),
                Mt5Symbol.name.in_(names),
            )
        )
    )
    missing = [n for n in names if n not in usable]
    if missing:
        raise ValidationError(
            "some symbols do not exist or are not active on this connection",
            details={"unknown": missing[:MAX_WATCH]},
        )
    _replace_watch(db, row, names)
    db.commit()
    return names


def _replace_watch(db: Session, row: Mt5Connection, names: list[str]) -> None:
    db.execute(delete(Mt5Watch).where(Mt5Watch.connection_id == row.id))
    db.add_all(Mt5Watch(connection_id=row.id, symbol=n, position=i) for i, n in enumerate(names))
    row.watch_count = len(names)
    if row.quotes_json:
        row.quotes_json = {k: v for k, v in row.quotes_json.items() if k in names}


def _drop_inactive_watch(db: Session, row: Mt5Connection) -> None:
    names = watch_names(db, row)
    active = set(
        db.scalars(
            select(Mt5Symbol.name).where(
                Mt5Symbol.connection_id == row.id,
                Mt5Symbol.active.is_(True),
                Mt5Symbol.name.in_(names),
            )
        )
    )
    kept = [n for n in names if n in active]
    if len(kept) != len(names):
        _replace_watch(db, row, kept)
