"""The OrderFlow development feed (docs/orderflow/API_DESIGN.md). Market data only.

Async on purpose: the collector lives on the server's event loop, and reading it there means a
reader never sees a half-applied update.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.db.base import get_db
from app.db.models import User
from app.orderflow import preference
from app.orderflow.collector import Collector, iso
from app.orderflow.flow import (
    INTERVALS,
    MAX_WINDOW_MS,
    MAX_WINDOW_SHORT_MS,
    MINUTE,
    Reset,
)
from app.orderflow.service import get_service
from app.orderflow.types import InstrumentSpec

router = APIRouter(prefix="/orderflow", tags=["orderflow feed"])
Interval = Literal["1s", "5s", "15s", "30s", "1m", "3m", "5m", "15m", "30m", "1h"]


def _view(depth: int = 10) -> dict[str, Any]:
    return {"enabled": get_settings().orderflow_enabled, **get_service().view(depth)}


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["binance", "mock"]
    symbol: str | None = Field(default=None, pattern=r"^[A-Z0-9-]{1,30}$")


@router.get("/feed")
async def read_feed(
    depth: int = Query(10, ge=1, le=50), _: User = Depends(get_current_user)
) -> dict[str, Any]:
    return _view(depth)


@router.post("/feed/start")
async def start_feed(
    body: StartIn, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    if not get_settings().orderflow_enabled:
        raise ValidationError("OrderFlow is turned off on this server (ORDERFLOW_ENABLED)")
    service = get_service()
    if body.symbol is not None:
        listing = await service.registry.read(body.source)
        # An unreadable list does not refuse the start: the collector retries and says why.
        if listing.instruments and body.symbol not in {i.symbol for i in listing.instruments}:
            raise ValidationError(f"{body.symbol} is not a gold perpetual of this source")
    await run_in_threadpool(preference.save, db, body.source, body.symbol)
    await service.start(body.source, body.symbol)
    return _view()


@router.post("/feed/stop")
async def stop_feed(
    _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    await run_in_threadpool(preference.save, db, None)
    await get_service().stop()
    return _view()


@router.get("/instruments")
async def list_instruments(_: User = Depends(get_current_user)) -> dict[str, Any]:
    """Every source with its gold perpetuals. A source that cannot be read says so."""
    return {"sources": await get_service().instruments()}


def live_data(instrument_id: str) -> tuple[Collector, dict[str, Any]]:
    """The running collector of this instrument, and what every answer about its data carries."""
    collector = get_service().collector
    spec = None if collector is None else collector.instrument
    if collector is None or spec is None or spec.instrument_id != instrument_id:
        raise NotFoundError("no live feed runs for this instrument")
    return collector, about_data(collector, spec, "LIVE")


def about_data(
    collector: Collector, spec: InstrumentSpec, mode: Literal["LIVE", "REPLAY"]
) -> dict[str, Any]:
    view = collector.view(1)
    return {
        "instrument_id": spec.instrument_id,
        "source": spec.data_source,
        "simulated": spec.simulated,
        "mode": mode,
        "status": view["status"],
        "usable": view["usable"],
        "reason": view["reason"],
        "last_event_at": view["health"]["last_event_at"],
        "gaps": view["quality"],
    }


@router.get("/instruments/{instrument_id}/book")
async def read_book(
    instrument_id: str,
    depth: int = Query(10, ge=1, le=200),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """The live book of the running instrument. `book` is null while it is not proven."""
    collector, about = live_data(instrument_id)
    return {**about, "book": collector.view(depth)["book"]}


@router.get("/instruments/{instrument_id}/delta")
async def read_delta(
    instrument_id: str,
    interval: Interval = "1m",
    cvd: Reset = "session",
    window_minutes: int = Query(60, ge=1, le=1440),
    limit: int = Query(200, ge=1, le=500),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Delta and CVD per bar, in one reading so both belong to the same moment."""
    check_window(interval, cvd, window_minutes)
    return delta_answer(*live_data(instrument_id), interval, cvd, window_minutes, limit)


def check_window(interval: Interval, cvd: Reset, window_minutes: int) -> None:
    interval_ms, window_ms = INTERVALS[interval], window_minutes * MINUTE
    if cvd == "rolling":
        longest = MAX_WINDOW_SHORT_MS if interval_ms < MINUTE else MAX_WINDOW_MS
        if not interval_ms <= window_ms <= longest:
            raise ValidationError(
                f"the rolling window must be from one bar ({interval}) to {longest // MINUTE} min"
            )


def delta_answer(
    collector: Collector,
    about: dict[str, Any],
    interval: Interval,
    cvd: Reset,
    window_minutes: int,
    limit: int,
) -> dict[str, Any]:
    flow = collector.flow
    return {
        **about,
        "interval": interval,
        "cvd_reset": cvd,
        "window_minutes": window_minutes if cvd == "rolling" else None,
        "since": None if flow.first_ms is None else iso(flow.first_ms),
        "missing_trades": flow.missing,
        "bars": collector.delta(INTERVALS[interval], limit, cvd, window_minutes * MINUTE),
    }


@router.get("/instruments/{instrument_id}/trades")
async def read_trades(
    instrument_id: str,
    limit: int = Query(50, ge=1, le=500),
    before: int | None = Query(None, ge=1, description="only trades with a smaller number"),
    min_qty: Decimal = Query(Decimal(0), ge=0, le=1_000_000),
    large: bool = False,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """The newest trades first. `large`: above the 99th percentile of the 2,000 before each."""
    collector, about = live_data(instrument_id)
    spec = collector.instrument
    assert spec is not None
    min_steps = int((min_qty / spec.step_size).to_integral_value(ROUND_CEILING))
    found = collector.trades(limit, min_steps=min_steps, before=before, large=large)
    return {
        **about,
        "large": large,
        "trades": found,
        "next_before": found[-1]["trade_id"] if len(found) == limit else None,
    }
