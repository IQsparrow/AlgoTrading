"""Market depth, the tick recorder and order flow (C-4 and C-5; docs/16 sections 9 and 10).

Market data only: nothing here can place an order. Depth needs the owner's broker session; order
flow reads the ticks the recorder stored while the live feed ran.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core import sessions
from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import IST, as_utc, now_utc
from app.db.base import get_db
from app.db.models import Instrument, MarketTick, TickRecording, User
from app.live.quotes import DepthLevel
from app.market import orderflow

router = APIRouter(tags=["order flow"])


def _instrument(db: Session, instrument_id: str) -> Instrument:
    """An instrument that has an order book: it needs a broker token and is not an index."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    if instrument.segment == "IDX":
        raise ValidationError(
            "an index is not traded, so it has no order book and no trades: pick its future, "
            "an option or a stock"
        )
    return instrument


def _str(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _side(levels: list[DepthLevel]) -> list[dict[str, Any]]:
    return [
        {"price": _str(level.price), "qty": _str(level.qty), "orders": _str(level.orders)}
        for level in levels
        if level.price is not None
    ]


@router.get("/market/depth/{instrument_id}")
def market_depth(
    instrument_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The five best bids and asks of one instrument, from the broker's feed."""
    instrument = _instrument(db, instrument_id)
    if not instrument.instrument_token:
        raise ValidationError(
            "this instrument has no broker token: refresh the contract files in Settings",
            details={"instrument_id": instrument_id},
        )
    from app.live import runtime as live_runtime
    from app.live.depth import get_depth_subscriptions

    runtime = live_runtime.get_runtime()
    stack = runtime.stack
    if stack is None:
        raise ValidationError("the live market-data stack is not available")
    exchange = stack.exchange_of(instrument)
    token = instrument.instrument_token
    books = get_depth_subscriptions(runtime.settings.live_max_depth_subscriptions, runtime.feed)
    books.view(exchange, token)
    now = now_utc()
    stale_after = runtime.settings.feed_stale_seconds
    quote = runtime.quotes.get(exchange, token)
    reason = ""
    fresh = (
        quote is not None
        and quote.depth_at is not None
        and (now - quote.depth_at).total_seconds() <= stale_after
    )
    if not fresh and books.may_pull(exchange, token, now):
        try:  # the stream has nothing recent: one REST quote, which also carries five levels
            stack.pull_quote(exchange, token, now)
        except AppError as exc:
            reason = exc.message
        quote = runtime.quotes.get(exchange, token)
    age = (
        None
        if quote is None or quote.depth_at is None
        else (now_utc() - quote.depth_at).total_seconds()
    )
    bids = [] if quote is None else _side(quote.bids)
    asks = [] if quote is None else _side(quote.asks)
    if not bids and not asks:
        state = "empty"
        reason = reason or (
            "No order book yet. " + live_runtime.feed_reason(runtime.feed.state, True)
            if not live_runtime.feed_supervised or runtime.feed.state != "CONNECTED"
            else "No order book yet: waiting for the first update."
        )
    elif age is None or age > stale_after:
        state = "stale"
        reason = reason or "This book is not updating: the market is closed or the feed is away."
    else:
        state = "live"
        reason = ""
    return {
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "exchange": exchange,
        "state": state,
        "reason": reason,
        "market_open": sessions.is_market_open(now),
        "feed_state": runtime.feed.state,
        "ltp": None if quote is None else _str(quote.ltp),
        "prev_close": None if quote is None else _str(quote.prev_close),
        "last_qty": None if quote is None else _str(quote.last_qty),
        "volume": None if quote is None else _str(quote.volume),
        "total_bid_qty": None if quote is None else _str(quote.total_bid_qty),
        "total_ask_qty": None if quote is None else _str(quote.total_ask_qty),
        "bids": bids,
        "asks": asks,
        "age_seconds": None if age is None else round(age, 1),
    }


class RecordingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_id: str


def _recordings(db: Session) -> dict[str, Any]:
    from app.live import runtime as live_runtime
    from app.live.tick_recorder import get_tick_log

    start, end = orderflow.day_bounds(now_utc().astimezone(IST).date())
    rows = db.execute(
        select(TickRecording, Instrument)
        .join(Instrument, Instrument.id == TickRecording.instrument_id)
        .order_by(TickRecording.created_at)
    ).all()
    items = []
    for recording, instrument in rows:
        today, last = db.execute(
            select(func.count(MarketTick.id), func.max(MarketTick.ts_utc)).where(
                MarketTick.instrument_id == instrument.id,
                MarketTick.ts_utc >= start,
                MarketTick.ts_utc < end,
            )
        ).one()
        items.append(
            {
                "instrument_id": instrument.id,
                "symbol": instrument.symbol,
                "segment": instrument.segment,
                "expiry_date": (
                    None if instrument.expiry_date is None else instrument.expiry_date.isoformat()
                ),
                "has_token": bool(instrument.instrument_token),
                "since": as_utc(recording.created_at).isoformat(),
                "ticks_today": int(today or 0),
                "last_tick_at": None if last is None else as_utc(last).isoformat(),
            }
        )
    settings = get_settings()
    feed_on = live_runtime.feed_supervised
    return {
        "recordings": items,
        "cap": settings.tick_max_recordings,
        "keep_days": settings.tick_keep_days,
        "feed_on": feed_on,
        "feed_reason": "" if feed_on else live_runtime.feed_reason("IDLE", True),
        "market_open": sessions.is_market_open(now_utc()),
        "recorder": get_tick_log().status(),
    }


@router.get("/market/tick-recordings")
def list_tick_recordings(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return _recordings(db)


@router.post("/market/tick-recordings")
def add_tick_recording(
    body: RecordingIn, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Start recording one instrument's trades. Owner only; at most TICK_MAX_RECORDINGS."""
    instrument = _instrument(db, body.instrument_id)
    if not instrument.instrument_token:
        raise ValidationError(
            "this instrument has no broker token, so the feed cannot stream it: refresh the "
            "contract files in Settings"
        )
    exists = db.scalar(select(TickRecording.id).where(TickRecording.instrument_id == instrument.id))
    if exists is None:
        cap = get_settings().tick_max_recordings
        count = db.scalar(select(func.count(TickRecording.id))) or 0
        if count >= cap:
            raise ValidationError(
                f"{cap} instruments are already recorded: stop one first",
                details={"cap": cap},
            )
        db.add(TickRecording(instrument_id=instrument.id))
        db.commit()
    return _recordings(db)


@router.delete("/market/tick-recordings/{instrument_id}")
def remove_tick_recording(
    instrument_id: str, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Stop recording. The ticks already stored are kept."""
    row = db.scalar(select(TickRecording).where(TickRecording.instrument_id == instrument_id))
    if row is not None:
        db.delete(row)
        db.commit()
    return _recordings(db)


@router.get("/market/orderflow/{instrument_id}")
def market_order_flow(
    instrument_id: str,
    day: date | None = Query(None, alias="date"),
    bucket: int = Query(5),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return orderflow.order_flow(db, _instrument(db, instrument_id), day=day, bucket=bucket)
