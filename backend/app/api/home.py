"""Home screen summary per market (docs/30 section 3.6, UX-1b). Read only."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.base import get_db
from app.db.models import User
from app.home import service

router = APIRouter(tags=["home"])


@router.get("/home")
def home(
    market: Literal["india", "forex"],
    connection_id: str | None = None,
    days: int = Query(service.DEFAULT_DAYS, ge=2, le=365),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """What is running and waiting, four numbers, an equity curve and the automation list."""
    if market == "india":
        return service.india(db, user, days=days)
    return service.forex(db, user, connection_id=connection_id, days=days)
