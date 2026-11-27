"""Outside signals for paper deployments (D96).

The webhook is unauthenticated because an outside sender cannot carry our login. It is tied to
one deployment by a secret token sent in the JSON body (never in the URL, so it is not logged).
A signal is a request: the engine and the risk checks still decide. Paper only.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.base import get_db
from app.db.models import User
from app.signals import service

router = APIRouter(tags=["signals"])
Action = Literal["ENTER_LONG", "ENTER_SHORT", "EXIT"]


class SignalBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    note: str = Field(default="", max_length=200)
    at: AwareDatetime | None = None  # for replaying history; a live signal uses the server clock
    dedupe_key: str | None = Field(default=None, max_length=64)


class WebhookBody(BaseModel):
    model_config = ConfigDict(extra="ignore")  # senders add their own fields
    token: str = Field(min_length=20, max_length=128)
    action: Action
    note: str = Field(default="", max_length=200)
    id: str | None = Field(default=None, max_length=64)  # the sender's own id, for de-duplication


@router.post("/paper/deployments/{deployment_id}/signals", status_code=201)
def submit_signal(
    deployment_id: str,
    body: SignalBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    signal = service.submit(
        db,
        user,
        deployment_id,
        action=body.action,
        at=body.at,
        note=body.note,
        dedupe_key=body.dedupe_key,
    )
    return service.to_public(signal, service.last_bar_ts(db, user, deployment_id))


@router.get("/paper/deployments/{deployment_id}/signals")
def list_signals(
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = service.list_signals(db, user, deployment_id)
    newest = service.last_bar_ts(db, user, deployment_id)
    return {"items": [service.to_public(r, newest) for r in rows]}


@router.post("/paper/deployments/{deployment_id}/signal-token")
def rotate_signal_token(
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """A new webhook token, shown once. The previous token stops working."""
    token = service.rotate_token(db, user, deployment_id)
    return {
        "token": token,
        "webhook_path": "/api/v1/signals/webhook",
        "body_example": {"token": token, "action": "ENTER_LONG", "note": "optional"},
    }


@router.delete("/paper/deployments/{deployment_id}/signal-token", status_code=204)
def revoke_signal_token(
    deployment_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    service.revoke_token(db, user, deployment_id)


@router.post("/signals/webhook", status_code=202)
def webhook(body: WebhookBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    signal = service.submit_by_token(
        db, body.token, action=body.action, note=body.note, dedupe_key=body.id
    )
    return {"accepted": True, "signal_id": signal.id, "status": signal.status}
