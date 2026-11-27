"""Ingestion API (docs/05): POST /data/ingest, GET /data/ingest/{job_id}."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.errors import NotFoundError
from app.core.time import as_utc
from app.data.registry import get_adapter
from app.data.service import run_ingestion
from app.data.timeframes import Timeframe
from app.db.base import get_db
from app.db.models import IngestionJob, Instrument, User

router = APIRouter(prefix="/data/ingest", tags=["market-data"])


class IngestRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source: Literal["csv", "synthetic", "fx_csv", "fx_synthetic"]
    instrument_id: str
    timeframe: Timeframe
    from_: AwareDatetime = Field(alias="from")
    to: AwareDatetime

    @model_validator(mode="after")
    def _window(self) -> IngestRequest:
        if self.from_ >= self.to:
            raise ValueError("'from' must be earlier than 'to'")
        return self


def serialize_job(job: IngestionJob) -> dict[str, Any]:
    return {
        "id": job.id,
        "source": job.source,
        "instrument_id": job.instrument_id,
        "timeframe": job.timeframe,
        "from": _iso(job.from_ts),
        "to": _iso(job.to_ts),
        "status": job.status,
        "rows_ingested": job.rows_ingested,
        "quality_report": job.quality_report_json,
        "error": job.error,
        "created_at": _iso(job.created_at) if job.created_at else None,
    }


def _iso(dt: datetime) -> str:
    return as_utc(dt).isoformat()


@router.post("")
def start_ingest(
    body: IngestRequest,
    _: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    instrument = db.get(Instrument, body.instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": body.instrument_id})
    adapter = get_adapter(body.source)
    job = run_ingestion(db, adapter, instrument, body.timeframe, body.from_, body.to)
    return serialize_job(job)


@router.get("/{job_id}")
def get_ingest_job(
    job_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise NotFoundError("ingestion job not found", details={"job_id": job_id})
    return serialize_job(job)
