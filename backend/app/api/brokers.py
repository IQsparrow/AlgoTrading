"""Broker catalogue and saved connections (D90, D91). Secrets are write-only."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.brokers import registry, service
from app.db.base import get_db
from app.db.models import User

router = APIRouter(tags=["brokers"])


class ConnectionCreate(BaseModel):
    broker_id: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=64)
    values: dict[str, str | None] = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=64)
    values: dict[str, str | None] | None = None


class LiveToggle(BaseModel):
    live: bool


@router.get("/brokers")
def list_brokers(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    return {"items": [d.to_public() for d in registry.descriptors()]}


@router.get("/broker-connections")
def list_connections(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": [service.to_public(c) for c in service.list_connections(db, user)]}


@router.post("/broker-connections", status_code=201)
def create_connection(
    body: ConnectionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    connection = service.create_connection(
        db, user, broker_id=body.broker_id, label=body.label, values=dict(body.values)
    )
    return service.to_public(connection)


@router.get("/broker-connections/{connection_id}")
def get_connection(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.to_public(service.get_connection(db, user, connection_id))


@router.patch("/broker-connections/{connection_id}")
def update_connection(
    connection_id: str,
    body: ConnectionUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    connection = service.update_connection(
        db,
        user,
        connection_id,
        label=body.label,
        values=None if body.values is None else dict(body.values),
    )
    return service.to_public(connection)


@router.delete("/broker-connections/{connection_id}", status_code=204)
def delete_connection(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    service.delete_connection(db, user, connection_id)


@router.post("/broker-connections/{connection_id}/live")
def set_live(
    connection_id: str,
    body: LiveToggle,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return service.to_public(service.set_live(db, user, connection_id, body.live))


@router.post("/broker-connections/{connection_id}/check")
def check_connection(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = service.check_connection(db, user, connection_id)
    return {"ok": result.ok, "message": result.message, "live": result.live}


@router.get("/broker-connections/{connection_id}/login-url")
def login_url(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    connection = service.get_connection(db, user, connection_id)
    integration = registry.get(connection.broker_id)
    credentials = service.credentials_of(connection)
    return {
        "url": integration.login_url(credentials),
        "redirect_url": credentials.get("redirect_url") or None,
        "is_live": connection.is_live,
        "auth": integration.descriptor.auth,
    }
