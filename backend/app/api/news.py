"""News and calendar events API (N-10). Everyone signed in reads; the owner writes."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.db.base import get_db
from app.db.models import User
from app.news import importing, service
from app.news.fields import moment

router = APIRouter(prefix="/news", tags=["news"])


class EventBody(BaseModel):
    """Text as typed; `app.news.fields` checks it, the same way for a file import."""

    model_config = ConfigDict(extra="forbid")
    title: str
    category: str
    summary: str = ""
    status: str = "scheduled"
    importance: str = "medium"
    country: str = ""
    currency: str = ""
    scheduled_at: str | None = None
    occurred_at: str | None = None
    actual: str | None = None
    consensus: str | None = None
    previous: str | None = None
    unit: str = ""
    source_name: str = ""
    source_url: str = ""


class NewEventBody(EventBody):
    client_ref: str = Field(min_length=8, max_length=72)


def _at(value: str | None, name: str, *, end: bool = False) -> datetime | None:
    if not value:
        return None
    at, date_only = moment(value, name)
    # A date as the end of a range includes that whole day.
    return at + timedelta(days=1) if end and date_only else at


@router.get("/events")
def list_events(
    as_of: str | None = None,
    since: str | None = Query(default=None, alias="from"),
    until: str | None = Query(default=None, alias="to"),
    importance: str = "",
    category: str = "",
    status: str = "",
    country: str = "",
    currency: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    del user
    return service.list_events(
        db,
        as_of=_at(as_of, "as_of", end=True),
        start=_at(since, "from"),
        end=_at(until, "to", end=True),
        filters={
            "importance": importance.lower(),
            "category": category.lower(),
            "status": status.lower(),
            "country": country.upper(),
            "currency": currency.upper(),
        },
        limit=limit,
        offset=offset,
    )


@router.get("/events/{event_id}")
def get_event(
    event_id: str,
    as_of: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    del user
    return service.detail(db, event_id, _at(as_of, "as_of", end=True))


@router.post("/events", status_code=201)
def create_event(
    body: NewEventBody,
    response: Response,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    fields = body.model_dump(exclude={"client_ref"})
    event_id, made = service.create(db, f"ui:{body.client_ref}", fields, user.id)
    if not made:
        response.status_code = 200
    return service.detail(db, event_id)


@router.post("/events/{event_id}/versions")
def correct_event(
    event_id: str,
    body: EventBody,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    service.correct(db, event_id, body.model_dump(), user.id)
    return service.detail(db, event_id)


@router.post("/import")
def import_events(
    file: UploadFile = File(...),
    dry_run: bool = False,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    data = file.file.read(importing.MAX_BYTES + 1)
    return importing.run(db, file.filename or "", data, user.id, dry_run=dry_run)
