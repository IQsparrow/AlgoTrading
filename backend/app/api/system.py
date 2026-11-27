"""Global kill switch API (D79). One switch for every paper account of the signed-in user."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.live.controls import global_kill_on, set_global_kill

router = APIRouter(prefix="/system", tags=["system"])


class GlobalKillBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@router.get("/kill-switch")
def get_global_kill(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del user
    return {"enabled": global_kill_on(db)}


@router.put("/kill-switch")
def put_global_kill(
    body: GlobalKillBody,
    user: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"enabled": set_global_kill(db, user, body.enabled, now_utc())}
