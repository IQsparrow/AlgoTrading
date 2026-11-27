"""Candle read API (docs/05). Rows: [ts_utc_iso, open, high, low, close, volume,
open_interest|null, flags]. A Forex pair's rows carry one more value: the spread (ask minus bid,
price units) or null; its OHLC is the mid price."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.data.provision import ensure_market_data
from app.data.timeframes import Timeframe
from app.db.base import get_db
from app.db.models import Candle, Instrument, User
from app.fx.pairs import is_fx

router = APIRouter(prefix="/candles", tags=["market-data"])

DEFAULT_LIMIT = 2000
MAX_LIMIT = 10000


def serialize_candle(c: Candle, with_spread: bool = False) -> list[Any]:
    flags = [f for f in (c.quality_flags or "").split(",") if f]
    row = _row(c, flags)
    if with_spread:
        row.append(None if c.spread is None else str(c.spread))
    return row


def _row(c: Candle, flags: list[str]) -> list[Any]:
    return [
        as_utc(c.ts_utc).isoformat(),
        str(c.open),
        str(c.high),
        str(c.low),
        str(c.close),
        str(c.volume),
        str(c.open_interest) if c.open_interest is not None else None,
        flags,
    ]


@router.get("")
def list_candles(
    instrument_id: str,
    timeframe: Timeframe,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[list[Any]]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    ensure_market_data(db, instrument, now_utc())

    start = as_utc(from_) if from_ is not None else None
    end = as_utc(to) if to is not None else None
    if start is not None and end is not None and start >= end:
        raise ValidationError("from must be earlier than to")

    base = select(Candle).where(
        Candle.instrument_id == instrument_id,
        Candle.timeframe == timeframe,
    )
    if end is not None:
        base = base.where(Candle.ts_utc <= end)

    if start is not None:
        # Forward window: earliest bars at/after `from`, ascending.
        stmt = base.where(Candle.ts_utc >= start).order_by(Candle.ts_utc.asc()).limit(limit)
        rows = db.scalars(stmt).all()
    else:
        # Backward window: latest bars up to `to` (or now), returned ascending.
        stmt = base.order_by(Candle.ts_utc.desc()).limit(limit)
        rows = list(reversed(db.scalars(stmt).all()))
    fx = is_fx(instrument)
    return [serialize_candle(r, fx) for r in rows]
