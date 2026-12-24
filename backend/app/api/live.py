"""Live feed API (docs/16): GET /api/v1/live/candles. Advances the feed to now and returns
the latest bars."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.candles import check_chart_timeframe, serialize_candle
from app.api.deps import get_current_user
from app.core.errors import NotFoundError
from app.core.sessions import is_market_open
from app.core.time import as_utc, now_utc
from app.data.chart_timeframes import load_chart_rows
from app.data.live import advance_live
from app.data.provision import ensure_market_data
from app.db.base import get_db
from app.db.models import IngestionJob, Instrument, User
from app.fx import sessions as fx_sessions
from app.fx.pairs import is_fx

router = APIRouter(prefix="/live", tags=["market-data"])

DEFAULT_LIVE_LIMIT = 300
MAX_LIVE_LIMIT = 1000


def _data_sources(db: Session, instrument_id: str) -> list[str]:
    stmt = (
        select(IngestionJob.source)
        .where(IngestionJob.instrument_id == instrument_id, IngestionJob.status == "SUCCEEDED")
        .distinct()
    )
    return sorted(db.scalars(stmt).all())


@router.get("/candles")
def live_candles(
    instrument_id: str,
    timeframe: str,
    limit: int = Query(DEFAULT_LIVE_LIMIT, ge=1, le=MAX_LIVE_LIMIT),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})

    fx = is_fx(instrument)
    check_chart_timeframe(timeframe, fx)
    now = now_utc()
    ensure_market_data(db, instrument, now)
    sources = _data_sources(db, instrument_id)
    # The live walk only extends purely synthetic series; real (CSV) series are never extended
    # with synthetic bars.
    if sources == ["synthetic"]:
        advance_live(db, instrument, now)

    rows = load_chart_rows(db, instrument_id, timeframe, start=None, end=None, limit=limit)
    return {
        "timeframe": timeframe,
        "data_sources": sources,
        "market_open": fx_sessions.is_open(now) if fx else is_market_open(now),
        "as_of": as_utc(now).isoformat(),
        "rows": [serialize_candle(r, fx) for r in rows],
    }
