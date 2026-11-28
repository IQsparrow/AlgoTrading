"""Strategy import routes (D106, D109, docs/26): list the importers, run one on a submitted source.

The result is an unsaved draft. No route here saves a strategy; the user saves through
POST /strategies and POST /strategies/{id}/versions. The source is not stored or logged.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.base import get_db
from app.db.models import User
from app.strategy_import import registry, service
from app.strategy_import.contract import (
    KINDS,
    MARKETS,
    MAX_SOURCE_BYTES,
    AnalysisContext,
    ImportSource,
)

router = APIRouter(prefix="/strategy-import", tags=["strategy-import"])


class RunRequest(BaseModel):
    """Lengths, kind, market and options are checked by the service, so a refusal has the usual
    error shape and says why."""

    model_config = ConfigDict(extra="forbid")
    kind: str
    content: str
    filename: str = ""
    market: str = "india"
    options: dict[str, str] = Field(default_factory=dict, max_length=8)


@router.get("/importers")
def importers(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    return {
        "items": [d.to_public() for d in registry.descriptors()],
        "limits": {"max_bytes": MAX_SOURCE_BYTES},
        "kinds": list(KINDS),
        "markets": list(MARKETS),
        "reserved_ids": list(registry.RESERVED_ANALYSER_IDS),
    }


@router.post("/importers/{importer_id}/run")
def run(
    importer_id: str,
    body: RunRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """A draft only: validated, never saved."""
    source = ImportSource(
        kind=body.kind,
        content=body.content,
        filename=body.filename,
        market=body.market,
        options=body.options,
    )
    return service.run_import(importer_id, source, AnalysisContext(db=db, user=user))
