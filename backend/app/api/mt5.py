"""MT5 bridge routes (docs/29 step 0, D112).

`/mt5/bridge/check-in` is called by the bridge program inside the user's MT5 terminal. It has no
app login: the pairing token in the body identifies one connection (the same idea as the signals
webhook, D96). Everything else needs a login and shows only the user's own connections.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.mt5 import service

router = APIRouter(prefix="/mt5", tags=["mt5"])


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=64)


class CheckIn(BaseModel):
    """Loose on purpose: the bridge may send fields a later version adds. Every value that is
    stored is checked in the service."""

    model_config = ConfigDict(extra="ignore")
    token: str = Field(min_length=20, max_length=128)
    bridge_version: str = Field(default="", max_length=32)
    terminal: dict[str, Any]
    account: dict[str, Any]
    quote: dict[str, Any] | None = None


@router.get("/connections")
def list_connections(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": [service.to_public(r) for r in service.list_connections(db, user)]}


@router.post("/connections", status_code=201)
def create_connection(
    body: ConnectionCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The pairing token is in this answer only. Paste it into the bridge's inputs."""
    row, token = service.create_connection(db, user, body.label)
    return {"connection": service.to_public(row), "token": token}


@router.post("/connections/{connection_id}/token")
def rotate_token(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """A new token, shown once. The previous one stops working at once."""
    return {"token": service.rotate_token(db, user, connection_id)}


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(
    connection_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    service.delete_connection(db, user, connection_id)


@router.post("/bridge/check-in")
def check_in(body: CheckIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = service.check_in(
        db,
        body.token,
        bridge_version=body.bridge_version,
        terminal=body.terminal,
        account=body.account,
        quote=body.quote,
    )
    return {
        "ok": True,
        "server_time": now_utc().isoformat(),
        "connection_id": row.id,
        "orders": [],  # step 0 never sends an order
    }
