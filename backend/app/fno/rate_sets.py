"""Stored rate sets (D97): drafts, activation, and loading the active set into the process.

Rates are server-wide: one backend process serves the app (D80), and statutory charges do not
differ by user. A set names the broker it describes in its label.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.core.time import now_utc
from app.db.models import RateSet, User
from app.fno import rates

DRAFT, ACTIVE, ARCHIVED = "DRAFT", "ACTIVE", "ARCHIVED"


def _checked(values: dict[str, Any]) -> dict[str, Any]:
    problems = rates.rate_set_problems(values)
    if problems:
        raise ValidationError("; ".join(problems), {"problems": problems})
    return values


def _label(label: str) -> str:
    clean = label.strip()
    if not clean or len(clean) > 64:
        raise ValidationError("label must be 1 to 64 characters")
    return clean


def to_public(row: RateSet) -> dict[str, Any]:
    return {
        "id": row.id,
        "version": row.version,
        "label": row.label,
        "status": row.status,
        "reviewed": row.reviewed,
        "rates_as_of": row.rates_as_of.isoformat(),
        "note": row.note,
        "values": row.values,
        "created_at": row.created_at.isoformat(),
        "activated_at": None if row.activated_at is None else row.activated_at.isoformat(),
    }


def list_sets(db: Session) -> list[RateSet]:
    return list(db.scalars(select(RateSet).order_by(RateSet.version.desc())))


def get_set(db: Session, set_id: str) -> RateSet:
    row = db.get(RateSet, set_id)
    if row is None:
        raise NotFoundError("rate set not found")
    return row


def create_draft(
    db: Session,
    owner: User,
    *,
    label: str,
    values: dict[str, Any],
    rates_as_of: date,
    note: str = "",
) -> RateSet:
    """`values` holds only the rates that differ from the built-in ones."""
    next_version = int(db.scalar(select(func.coalesce(func.max(RateSet.version), 0))) or 0) + 1
    row = RateSet(
        version=next_version,
        label=_label(label),
        status=DRAFT,
        rates_as_of=rates_as_of,
        note=note.strip()[:500],
        values=_checked(values),
        created_by=owner.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_draft(
    db: Session,
    set_id: str,
    *,
    label: str | None = None,
    values: dict[str, Any] | None = None,
    rates_as_of: date | None = None,
    note: str | None = None,
) -> RateSet:
    row = get_set(db, set_id)
    if row.status != DRAFT:
        raise ValidationError(
            "only a draft can be edited; create a new rate set to change rates in force"
        )
    if label is not None:
        row.label = _label(label)
    if values is not None:
        row.values = _checked(values)
    if rates_as_of is not None:
        row.rates_as_of = rates_as_of
    if note is not None:
        row.note = note.strip()[:500]
    db.commit()
    db.refresh(row)
    return row


def delete_draft(db: Session, set_id: str) -> None:
    row = get_set(db, set_id)
    if row.status != DRAFT:
        raise ValidationError("only a draft can be deleted; used rate sets are kept for history")
    db.delete(row)
    db.commit()


def _apply(row: RateSet | None) -> None:
    if row is None:
        rates.apply_rate_set(None)
        return
    rates.apply_rate_set(
        row.values,
        version=row.version,
        label=row.label,
        as_of=row.rates_as_of.isoformat(),
        reviewed=row.reviewed,
    )


def activate(db: Session, set_id: str, *, reviewed: bool) -> RateSet:
    """Put a draft in force. `reviewed` is the owner's statement that the figures were checked
    against the exchange and broker schedules; without it results keep the review warning."""
    row = get_set(db, set_id)
    if row.status != DRAFT:
        raise ValidationError("only a draft can be activated")
    _checked(row.values)
    for other in db.scalars(select(RateSet).where(RateSet.status == ACTIVE)):
        other.status = ARCHIVED
    row.status = ACTIVE
    row.reviewed = reviewed
    row.activated_at = now_utc()
    db.commit()
    db.refresh(row)
    _apply(row)
    return row


def use_builtin(db: Session) -> None:
    """Go back to the built-in placeholder rates."""
    for other in db.scalars(select(RateSet).where(RateSet.status == ACTIVE)):
        other.status = ARCHIVED
    db.commit()
    _apply(None)


def load_active(db: Session) -> RateSet | None:
    """Called at startup: put the stored active set in force, or the built-in rates."""
    row = db.scalar(select(RateSet).where(RateSet.status == ACTIVE))
    _apply(row)
    return row
