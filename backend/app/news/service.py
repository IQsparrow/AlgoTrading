"""Create, correct and read events. A version is added, never edited."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import NewsEvent, NewsEventVersion
from app.news.fields import VALUE_FIELDS, clean_fields

# A row recorded this long after its event says it was added later: not what was known then.
LATE_AFTER = timedelta(days=1)
_TIMES = ("scheduled_at", "occurred_at", "event_at")


def _same(row: NewsEventVersion, fields: Mapping[str, Any]) -> bool:
    for name, value in fields.items():
        stored = getattr(row, name)
        if name in _TIMES and stored is not None:
            stored = as_utc(stored)
        if stored != value:
            return False
    return True


def current(db: Session, event: NewsEvent) -> NewsEventVersion:
    row = db.get(NewsEventVersion, (event.id, event.latest_version))
    assert row is not None  # an event is written together with its first version
    return row


def add_version(
    db: Session,
    event: NewsEvent,
    fields: Mapping[str, Any],
    user_id: str,
    origin: str,
    now: datetime,
) -> NewsEventVersion:
    row = NewsEventVersion(
        event_id=event.id,
        version=event.latest_version,
        known_at=now,
        created_by=user_id,
        origin=origin,
        backfilled=fields["event_at"] < now - LATE_AFTER,
        **fields,
    )
    db.add(row)
    return row


def find_by_ref(db: Session, client_ref: str) -> NewsEvent | None:
    return db.scalar(select(NewsEvent).where(NewsEvent.client_ref == client_ref))


def upsert(
    db: Session,
    client_ref: str,
    fields: Mapping[str, Any],
    user_id: str,
    origin: str,
    now: datetime,
) -> tuple[NewsEvent, str]:
    """The event with this reference, made or brought up to date. Returns "created", "changed" or
    "unchanged". The caller commits."""
    event = find_by_ref(db, client_ref)
    if event is None:
        event = NewsEvent(client_ref=client_ref, latest_version=1, created_at=now)
        db.add(event)
        db.flush()
        add_version(db, event, fields, user_id, origin, now)
        return event, "created"
    if _same(current(db, event), fields):
        return event, "unchanged"
    event.latest_version += 1
    add_version(db, event, fields, user_id, origin, now)
    return event, "changed"


def commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValidationError(
            "this event was changed at the same time; reload and try again"
        ) from (None)


def create(db: Session, client_ref: str, raw: Mapping[str, Any], user_id: str) -> tuple[str, bool]:
    """A hand-entered event. The same reference again returns the first one untouched."""
    existing = find_by_ref(db, client_ref)
    if existing is not None:
        return existing.id, False
    event, _ = upsert(db, client_ref, clean_fields(raw), user_id, "manual", now_utc())
    commit(db)
    return event.id, True


def correct(db: Session, event_id: str, raw: Mapping[str, Any], user_id: str) -> None:
    event = db.get(NewsEvent, event_id)
    if event is None:
        raise NotFoundError("event not found")
    upsert(db, event.client_ref, clean_fields(raw), user_id, "manual", now_utc())
    commit(db)


def _moment_text(at: datetime | None, date_only: bool) -> str | None:
    if at is None:
        return None
    utc = as_utc(at)
    return utc.date().isoformat() if date_only else utc.isoformat().replace("+00:00", "Z")


def _number_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def shown(row: NewsEventVersion) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.event_id,
        "version": row.version,
        "known_at": _moment_text(row.known_at, False),
        "origin": row.origin,
        "backfilled": row.backfilled,
        "scheduled_at": _moment_text(row.scheduled_at, row.scheduled_date_only),
        "occurred_at": _moment_text(row.occurred_at, row.occurred_date_only),
    }
    for name in (
        "title",
        "summary",
        "category",
        "status",
        "importance",
        "country",
        "currency",
        "unit",
        "source_name",
        "source_url",
    ):
        out[name] = getattr(row, name)
    for name in VALUE_FIELDS:
        out[name] = _number_text(getattr(row, name))
    return out


def list_events(
    db: Session,
    *,
    as_of: datetime | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    filters: Mapping[str, str] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Events as they stood at `as_of` (now when absent), newest event time first."""
    known = select(
        NewsEventVersion.event_id, func.max(NewsEventVersion.version).label("version")
    ).group_by(NewsEventVersion.event_id)
    if as_of is not None:
        known = known.where(NewsEventVersion.known_at <= as_of)
    latest = known.subquery()
    query = select(NewsEventVersion).join(
        latest,
        and_(
            NewsEventVersion.event_id == latest.c.event_id,
            NewsEventVersion.version == latest.c.version,
        ),
    )
    if start is not None:
        query = query.where(NewsEventVersion.event_at >= start)
    if end is not None:
        query = query.where(NewsEventVersion.event_at < end)
    for name, value in (filters or {}).items():
        if value:
            query = query.where(getattr(NewsEventVersion, name) == value)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(NewsEventVersion.event_at.desc(), NewsEventVersion.title)
        .limit(limit)
        .offset(offset)
    )
    return {"items": [shown(row) for row in rows], "total": total}


def detail(db: Session, event_id: str, as_of: datetime | None = None) -> dict[str, Any]:
    """One event with every version known at `as_of`, newest first."""
    query = select(NewsEventVersion).where(NewsEventVersion.event_id == event_id)
    if as_of is not None:
        query = query.where(NewsEventVersion.known_at <= as_of)
    rows = list(db.scalars(query.order_by(NewsEventVersion.version.desc())))
    if not rows:
        raise NotFoundError("event not found")
    return {**shown(rows[0]), "history": [shown(row) for row in rows]}
