"""Instrument master read API (docs/05 Instruments & Market Data)."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import NotFoundError, ValidationError
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import Instrument, User
from app.fx import FX_EXCHANGE
from app.mt5 import MT5_EXCHANGE

router = APIRouter(prefix="/instruments", tags=["market-data"])


def serialize_instrument(i: Instrument) -> dict[str, Any]:
    return {
        "id": i.id,
        "symbol": i.symbol,
        "exchange": i.exchange,
        "segment": i.segment,
        "name": i.name,
        "lot_size": i.lot_size,
        "tick_size": str(i.tick_size),
        "active": i.active,
        "underlying_symbol": i.underlying_symbol,
        "expiry_date": i.expiry_date.isoformat() if i.expiry_date else None,
        "strike": str(i.strike) if i.strike is not None else None,
        "option_type": i.option_type,
        "data_source": i.data_source,
        "instrument_token": i.instrument_token,
        "tradable": i.tradable,
    }


@router.get("")
def list_instruments(
    segment: str | None = None,
    exchange: str | None = None,
    q: str | None = None,
    underlying: str | None = None,
    expiry: date | None = None,
    limit: int = Query(100, ge=1, le=500),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Instrument).where(Instrument.active.is_(True))
    if segment:
        stmt = stmt.where(Instrument.segment == segment.strip().upper())
    if exchange:
        stmt = stmt.where(Instrument.exchange == exchange.strip().upper())
    else:
        # Forex pairs live in their own workspace (GLOBAL-SIM) and a broker's (MT5) bars are read
        # through /mt5; ask for exchange=FX or MT5 to list them.
        stmt = stmt.where(Instrument.exchange.notin_((FX_EXCHANGE, MT5_EXCHANGE)))
    if underlying and underlying.strip():
        stmt = stmt.where(Instrument.underlying_symbol == underlying.strip().upper())
    if expiry is not None:
        stmt = stmt.where(Instrument.expiry_date == expiry)
    if q and q.strip():
        needle = q.strip()
        stmt = stmt.where(
            or_(
                Instrument.symbol.icontains(needle, autoescape=True),
                Instrument.name.icontains(needle, autoescape=True),
            )
        )
    rows = db.scalars(stmt.order_by(Instrument.symbol).limit(limit)).all()
    return [serialize_instrument(r) for r in rows]


@router.get("/{instrument_id}")
def get_instrument(
    instrument_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    return serialize_instrument(instrument)


@router.get("/{instrument_id}/quote")
def get_instrument_quote(
    instrument_id: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One live quote for an instrument with a broker token. It never provides a model price."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    if not instrument.instrument_token:
        raise ValidationError(
            "this instrument has no broker token",
            details={"instrument_id": instrument_id},
        )
    from app.live.quote_subscriptions import get_quote_subscription_manager
    from app.live.runtime import get_runtime

    runtime = get_runtime()
    stack = runtime.stack
    if stack is None:
        raise ValidationError("the live market-data stack is not available")
    exchange = stack.exchange_of(instrument)
    manager = get_quote_subscription_manager(runtime.settings.live_max_subscriptions, runtime.feed)
    holder = f"instrument-quote:{instrument.id}"
    token = instrument.instrument_token
    subscription_note: str | None = None
    try:
        dropped = manager.acquire(exchange, token, holder)
    except ValidationError as exc:
        # Every stream slot is held by an open screen: answer from one REST quote instead.
        dropped, subscription_note = [], exc.message
    try:
        stack.pull_quote(exchange, token, now_utc())
    finally:
        # One answer, no lasting hold: the key stays streamed until its slot is needed (I-2F).
        manager.release(exchange, token, holder)
    now = now_utc()
    quote = runtime.quotes.get(exchange, instrument.instrument_token)
    age = runtime.quotes.age_seconds(exchange, instrument.instrument_token, now)
    stale = quote is None or age is None or age > runtime.settings.feed_stale_seconds
    dropped_notice = manager.drop_notice(exchange, instrument.instrument_token)
    return {
        "instrument_id": instrument.id,
        "exchange": exchange,
        "token": instrument.instrument_token,
        "ltp": None if quote is None or quote.ltp is None else str(quote.ltp),
        "bid": None if quote is None or quote.bid is None else str(quote.bid),
        "ask": None if quote is None or quote.ask is None else str(quote.ask),
        "volume": None if quote is None or quote.volume is None else str(quote.volume),
        "open_interest": (
            None if quote is None or quote.open_interest is None else str(quote.open_interest)
        ),
        "feed_time": (
            None if quote is None or quote.exchange_ts is None else quote.exchange_ts.isoformat()
        ),
        "received_at": None if quote is None else quote.received_at.isoformat(),
        "age_seconds": None if age is None else round(age, 3),
        "stale": stale,
        "dropped": dropped_notice,
        "dropped_keys": [{"exchange": ex, "token": tok} for ex, tok in dropped],
        "subscribed": subscription_note is None,
        "subscription_note": subscription_note,
    }
