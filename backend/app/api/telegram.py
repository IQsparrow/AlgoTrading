"""Telegram signal reader (D107, docs/27): connection, signal links, dry run, message log.

Every route needs a login and works on the caller's own data only. The connection's secret is
write-only. Nothing here places a trade: a matching message becomes an outside signal for a
paper deployment, and the engine and the risk checks still decide.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.db.base import get_db
from app.db.models import User
from app.telegram import parser, poller, registry, service
from app.telegram.parser import ParseRules

router = APIRouter(prefix="/telegram", tags=["telegram"])


class ConnectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader_id: str = Field(default="bot_api", min_length=1, max_length=32)
    values: dict[str, str | None] = Field(default_factory=dict)


class LinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chat_id: int = Field(ge=-(2**62), le=2**62)
    deployment_id: str = Field(min_length=1, max_length=64)
    rules: ParseRules
    label: str = Field(default="", max_length=64)
    enabled: bool = False


class LinkUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(default=None, max_length=64)
    rules: ParseRules | None = None
    enabled: bool | None = None


class ParseTest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=parser.MAX_TEXT)
    rules: ParseRules | None = None
    link_id: str | None = Field(default=None, max_length=64)
    edited: bool = False
    forwarded: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> ParseTest:
        if (self.rules is None) == (self.link_id is None):
            raise ValueError("give either rules or link_id")
        return self


@router.get("/readers")
def list_readers(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    return {"items": [d.to_public() for d in registry.descriptors()]}


@router.get("/status")
def reader_status(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    settings = get_settings()
    connection = service.get_connection(db, user)
    links = service.list_links(db, user)
    return {
        "enabled": settings.telegram_reader_enabled,
        "poll_seconds": settings.telegram_poll_seconds,
        "max_message_age_seconds": settings.telegram_max_message_age_seconds,
        "poller": poller.current_status(),
        "connection": None if connection is None else service.connection_public(connection),
        "links": {"total": len(links), "enabled": sum(1 for link in links if link.enabled)},
        "log_retention": {"days": service.LOG_KEEP_DAYS, "rows": service.LOG_KEEP_ROWS},
    }


@router.get("/connection")
def get_connection(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    connection = service.get_connection(db, user)
    return {"connection": None if connection is None else service.connection_public(connection)}


@router.put("/connection")
def save_connection(
    body: ConnectionBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    connection = service.save_connection(
        db, user, reader_id=body.reader_id, values=dict(body.values)
    )
    return {"connection": service.connection_public(connection)}


@router.delete("/connection", status_code=204)
def delete_connection(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    service.delete_connection(db, user)


@router.post("/connection/check")
def check_connection(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.check_connection(db, user)


@router.get("/chats")
def list_chats(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": service.list_chats(db, user)}


@router.get("/links")
def list_links(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": [service.link_public(db, link) for link in service.list_links(db, user)]}


@router.post("/links", status_code=201)
def create_link(
    body: LinkCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    link = service.create_link(
        db,
        user,
        chat_id=body.chat_id,
        deployment_id=body.deployment_id,
        rules=body.rules,
        label=body.label,
        enabled=body.enabled,
    )
    return service.link_public(db, link)


@router.get("/links/{link_id}")
def get_link(
    link_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.link_public(db, service.get_link(db, user, link_id))


@router.patch("/links/{link_id}")
def update_link(
    link_id: str,
    body: LinkUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    link = service.update_link(
        db, user, link_id, label=body.label, rules=body.rules, enabled=body.enabled
    )
    return service.link_public(db, link)


@router.delete("/links/{link_id}", status_code=204)
def delete_link(
    link_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    service.delete_link(db, user, link_id)


@router.get("/links/{link_id}/messages")
def list_messages(
    link_id: str,
    limit: int = Query(default=100, ge=1, le=service.LOG_KEEP_ROWS),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"items": service.list_messages(db, user, link_id, limit)}


@router.post("/parse-test")
def parse_test(
    body: ParseTest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """What a sample message would become. Creates nothing, stores nothing, never calls the AI."""
    rules = body.rules
    if rules is None:
        rules = ParseRules.model_validate(service.get_link(db, user, body.link_id or "").rules)
    result = parser.parse(rules, body.text, edited=body.edited, forwarded=body.forwarded)
    return {
        **result.to_public(),
        "ai_would_be_asked": result.outcome == parser.NO_MATCH and rules.ai_parse,
        "signal_created": False,
    }
