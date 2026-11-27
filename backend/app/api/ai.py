"""AI assistance routes (D94): providers, saved connections, usage, and the two use cases.

Keys are write-only. No route saves a strategy or changes anything in the trading path.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai import registry, service
from app.ai.explain import explain_backtest
from app.ai.strategy_draft import draft_strategy
from app.api.deps import get_current_user
from app.db.base import get_db
from app.db.models import User

router = APIRouter(prefix="/ai", tags=["ai"])


class ConnectionCreate(BaseModel):
    provider_id: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=64)
    secrets: dict[str, str] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)


class ConnectionUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=64)
    secrets: dict[str, str] | None = None
    config: dict[str, Any] | None = None
    is_default: bool | None = None


class DraftRequest(BaseModel):
    idea: str = Field(min_length=1, max_length=4000)
    timeframe: str | None = None
    segment: str | None = None


class ExplainRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=64)
    question: str | None = Field(default=None, max_length=1000)


@router.get("/providers")
def providers(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    return {
        "items": [d.to_public() for d in registry.descriptors()],
        "use_cases": list(service.USE_CASES),
        "default_monthly_token_budget": service.DEFAULT_MONTHLY_TOKENS,
    }


@router.get("/connections")
def list_connections(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"items": [service.to_public(c) for c in service.list_connections(db, user)]}


@router.post("/connections", status_code=201)
def create_connection(
    body: ConnectionCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    connection = service.create_connection(
        db,
        user,
        provider_id=body.provider_id,
        label=body.label,
        secrets=body.secrets,
        config=body.config,
    )
    return service.to_public(connection)


@router.patch("/connections/{connection_id}")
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
        secrets=body.secrets,
        config=body.config,
        is_default=body.is_default,
    )
    return service.to_public(connection)


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(
    connection_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    service.delete_connection(db, user, connection_id)


@router.get("/usage")
def usage(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.usage(db, user)


@router.post("/strategy-draft")
def strategy_draft(
    body: DraftRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """A draft only: validated, never saved. Save it through POST /strategies/{id}/versions."""
    return draft_strategy(
        db, user, idea=body.idea, timeframe=body.timeframe, segment=body.segment
    )


@router.post("/explain-backtest")
def explain(
    body: ExplainRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return explain_backtest(db, user, run_id=body.run_id, question=body.question)
