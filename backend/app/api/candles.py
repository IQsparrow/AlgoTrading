"""Candle read API (docs/05). Rows: [ts_utc_iso, open, high, low, close, volume,
open_interest|null, flags]. A Forex pair's rows carry one more value: the spread (ask minus bid,
price units) or null; its OHLC is the mid price."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.data.provision import ensure_market_data
from app.data.timeframes import Timeframe
from app.db.base import get_db
from app.db.models import Candle, Instrument, User
from app.fx.pairs import is_fx
from app.live.clock import flattrade_to_utc

router = APIRouter(prefix="/candles", tags=["market-data"])

DEFAULT_LIMIT = 2000
MAX_LIMIT = 10000
HISTORY_INTERVALS = {"1m": "1", "5m": "5", "15m": "15", "1h": "60", "1d": "1"}


@router.get("/history")
def history_for_instrument(
    instrument_id: str,
    timeframe: str = "1m",
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Stored read-only broker bars, fetching only the older requested range when a session exists.
    Synthetic and already-provisioned series are never mixed with Flattrade history."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    if timeframe not in HISTORY_INTERVALS:
        raise ValidationError(
            "unsupported history timeframe",
            details={"timeframe": timeframe, "supported": sorted(HISTORY_INTERVALS)},
        )
    start = as_utc(from_) if from_ is not None else None
    end = as_utc(to) if to is not None else now_utc()
    if start is not None and start >= end:
        raise ValidationError("from must be earlier than to")

    if start is not None and instrument.instrument_token:
        try:
            from app.live.runtime import get_runtime

            runtime = get_runtime()
            stack = runtime.stack
            if stack is None:
                raise ValidationError("the live market-data stack is not available")
            exchange = stack.exchange_of(instrument)
            if timeframe == "1d":
                payload = stack.client.call(
                    "EODChartData",
                    {
                        "sym": f"{exchange}:{instrument.symbol}",
                        "from": start.date().isoformat(),
                        "to": end.date().isoformat(),
                    },
                )
            else:
                payload = stack.client.call(
                    "TPSeries",
                    {
                        "exch": exchange,
                        "token": instrument.instrument_token,
                        "st": str(int(start.timestamp())),
                        "et": str(int(end.timestamp())),
                        "intrv": HISTORY_INTERVALS[timeframe],
                    },
                )
        except AppError:
            raise
        rows = payload if isinstance(payload, list) else []
        interval = {
            "1m": 60,
            "5m": 300,
            "15m": 900,
            "1h": 3600,
            "1d": 86400,
        }[timeframe]
        now = now_utc()
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            stamp = raw.get("time")
            try:
                if not isinstance(stamp, (str, int, float, Decimal)):
                    raise TypeError("unsupported Flattrade time")
                ts = flattrade_to_utc(stamp)
            except (AttributeError, TypeError, ValueError):
                continue
            if ts + timedelta(seconds=interval) > now:
                continue
            try:
                values = {
                    "open": Decimal(str(raw["into"])),
                    "high": Decimal(str(raw["inth"])),
                    "low": Decimal(str(raw["intl"])),
                    "close": Decimal(str(raw["intc"])),
                    "volume": Decimal(str(raw.get("v", "0") or "0")),
                    "open_interest": (
                        None if raw.get("oi") in (None, "") else Decimal(str(raw["oi"]))
                    ),
                }
            except (KeyError, TypeError, ArithmeticError):
                continue
            existing = db.scalar(
                select(Candle).where(
                    Candle.instrument_id == instrument.id,
                    Candle.timeframe == timeframe,
                    Candle.ts_utc == ts,
                )
            )
            if existing is None:
                db.add(
                    Candle(
                        instrument_id=instrument.id,
                        timeframe="60m" if timeframe == "1h" else timeframe,
                        ts_utc=ts,
                        quality_flags="",
                        **values,
                    )
                )
        db.commit()

    stored = select(Candle).where(
        Candle.instrument_id == instrument_id,
        Candle.timeframe == ("60m" if timeframe == "1h" else timeframe),
    )
    if end is not None:
        stored = stored.where(Candle.ts_utc <= end)
    if start is not None:
        stored = stored.where(Candle.ts_utc >= start).order_by(Candle.ts_utc.asc()).limit(limit)
    else:
        stored = stored.order_by(Candle.ts_utc.desc()).limit(limit)
        backward_bars = list(reversed(db.scalars(stored).all()))
        return {"items": [serialize_candle(c) for c in backward_bars], "next_from": None}
    forward_bars = db.scalars(stored).all()
    return {
        "items": [serialize_candle(c) for c in forward_bars],
        "next_from": None if len(forward_bars) < limit else forward_bars[0].ts_utc.isoformat(),
    }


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
