"""The Indian order-flow feed (docs/indian-orderflow/13). Market data only, and for owners only:
Upstox allows its data to be shown to the account holder and to nobody else.

Async on purpose: the collector lives on the server's event loop, so a reader never sees a
half-applied update.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import require_owner
from app.core.config import get_settings
from app.core.errors import ValidationError
from app.db.base import get_db
from app.db.models import User
from app.india_orderflow import preference, watchlist
from app.india_orderflow.instruments import Watch
from app.india_orderflow.service import SOURCES, NoToken, get_service, token_of
from app.india_orderflow.stream import MAX_HALF, DomRequest, DomStream, RowSize

router = APIRouter(prefix="/india-orderflow", tags=["indian order flow"])


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["upstox", "simulated", "simulated_deep"]


class WatchIn(BaseModel):
    """One name, and what of it to follow besides the index or share itself."""

    model_config = ConfigDict(extra="forbid")
    underlying: str = Field(min_length=1, max_length=50)
    future: bool = True
    next_future: bool = False
    strikes_around: int | None = Field(default=None, ge=0, le=watchlist.MAX_STRIKES_AROUND)
    option_expiries: int = Field(default=1, ge=1, le=watchlist.MAX_EXPIRIES)


class WatchListIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[WatchIn] = Field(min_length=1, max_length=50)


def _view(user: User) -> dict[str, Any]:
    return {"enabled": get_settings().indian_orderflow_enabled, **get_service().view(user.id)}


def _missing(db: Session, user: User) -> str:
    """What this owner still has to do before Upstox can be used; "" when nothing."""
    try:
        token_of(db, user.id)
    except NoToken as exc:
        return str(exc)
    return ""


@router.get("/providers")
async def list_providers(
    user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Each source, what it can prove, and whether it can be started."""
    missing = await run_in_threadpool(_missing, db, user)
    return {
        "providers": [
            {
                "id": source,
                "label": capabilities.label,
                "simulated": capabilities.simulated,
                "missing": missing if source == "upstox" else "",
                "capabilities": capabilities.to_public(),
            }
            for source, capabilities in SOURCES.items()
        ]
    }


@router.get("/feed-health")
async def read_feed_health(user: User = Depends(require_owner)) -> dict[str, Any]:
    return _view(user)


@router.get("/order-book")
async def read_order_book(
    instrument_id: str = Query(min_length=1, max_length=80),
    row: RowSize = 1,
    half: int = Query(default=15, ge=5, le=MAX_HALF),
    user: User = Depends(require_owner),
) -> dict[str, Any]:
    """The price ladder of one contract now: what the live screen gets as its first message."""
    service = get_service()
    request = DomRequest(instrument_id, row, half)
    message = DomStream(request, lambda: service.collector_for(user.id)).next()
    assert message is not None  # a first message is never "nothing new"
    return {k: v for k, v in message.items() if k not in ("channel", "type", "seq")}


@router.post("/feed/start")
async def start_feed(
    body: StartIn, user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    if not get_settings().indian_orderflow_enabled:
        raise ValidationError(
            "Indian order flow is turned off on this server (INDIAN_ORDERFLOW_ENABLED)"
        )
    service = get_service()
    if service.running and service.user_id != user.id:
        raise ValidationError("Another owner's feed is running. Stop it first.")
    if body.source == "upstox":
        missing = await run_in_threadpool(_missing, db, user)
        if missing:
            raise ValidationError(missing)
    await run_in_threadpool(preference.save, db, body.source, user.id)
    await service.start(body.source, user.id)
    return _view(user)


@router.post("/feed/stop")
async def stop_feed(
    user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    await run_in_threadpool(preference.save, db, None)
    await get_service().stop()
    return _view(user)


def _watch_list(db: Session, user: User) -> dict[str, Any]:
    watches, chosen = watchlist.load(db, user.id)
    return {
        "items": [
            {
                "underlying": watch.underlying,
                "exchange": watch.exchange,
                "future": watch.future,
                "next_future": watch.next_future,
                "strikes_around": watch.strikes_around,
                "option_expiries": watch.option_expiries,
            }
            for watch in watches
        ],
        "chosen": chosen,
        "limit": get_settings().indian_orderflow_max_instruments,
    }


@router.get("/watch-list")
async def read_watch_list(
    user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The names the feed follows, most important first."""
    return await run_in_threadpool(_watch_list, db, user)


@router.put("/watch-list")
async def write_watch_list(
    body: WatchListIn, user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Replaces the list. This owner's running feed starts again with it."""
    wanted = [Watch(**item.model_dump()) for item in body.items]
    limit = get_settings().indian_orderflow_max_instruments
    await run_in_threadpool(watchlist.save, db, user.id, wanted, limit)
    await get_service().reload(user.id)
    return await run_in_threadpool(_watch_list, db, user)
