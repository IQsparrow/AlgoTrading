"""Candle read API (docs/05). Rows: [ts_utc_iso, open, high, low, close, volume,
open_interest|null, flags]. A Forex pair's rows carry one more value: the spread (ask minus bid,
price units) or null; its OHLC is the mid price."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.data import broker_history
from app.data.chart_timeframes import load_chart_rows, parse_chart_timeframe
from app.data.provision import ensure_market_data
from app.db.base import get_db
from app.db.models import Candle, Instrument, User
from app.fx.pairs import is_fx

router = APIRouter(prefix="/candles", tags=["market-data"])

DEFAULT_LIMIT = 2000
MAX_LIMIT = 10000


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
    """Stored Flattrade bars of one series, after fetching the part of [from, to] not yet loaded
    (app.data.broker_history.load_history has the rules).

    Response: `items` (rows as `serialize_candle`, oldest first, the newest `limit` bars of the
    range); `next_from`/`next_to`: the next OLDER range to ask for, passed back as `from`/`to`,
    or null when nothing older exists (paging ends); `source`: the series' data source
    ("flattrade", "synthetic", another source, or null when unknown); `connected`: whether a
    Flattrade session was usable; `message`: why not (or a broker failure), else null.
    """
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    broker_history.stored_timeframe(timeframe)  # 422 for an unsupported timeframe
    start = as_utc(from_) if from_ is not None else None
    end = as_utc(to) if to is not None else now_utc()
    if start is not None and start >= end:
        raise ValidationError("from must be earlier than to")
    page = broker_history.load_history(
        db,
        instrument,
        timeframe,
        start,
        end,
        limit,
        broker_history.current_broker(),
        now_utc(),
    )
    return {
        "items": [serialize_candle(c) for c in page.bars],
        "next_from": _iso(page.next_from),
        "next_to": _iso(page.next_to),
        "source": page.source,
        "connected": page.connected,
        "message": page.message,
    }


@router.delete("/synthetic")
def delete_synthetic_bars(
    instrument_id: str,
    timeframe: str | None = None,
    _: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Owner only: remove the synthetic bars (and their ingestion jobs) of a real instrument's
    series so Flattrade history can be loaded there. `timeframe` omitted: every timeframe."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    removal = broker_history.delete_synthetic_series(db, instrument, timeframe)
    return {
        "instrument_id": instrument.id,
        "timeframes": removal.timeframes,
        "candles_deleted": removal.candles_deleted,
        "jobs_deleted": removal.jobs_deleted,
    }


def _iso(ts: datetime | None) -> str | None:
    return None if ts is None else as_utc(ts).isoformat()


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
    timeframe: str,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    to: AwareDatetime | None = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[list[Any]]:
    """Stored bars, or bars of any chart timeframe built on read (C-2, D131)."""
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    fx = is_fx(instrument)
    check_chart_timeframe(timeframe, fx)
    ensure_market_data(db, instrument, now_utc())

    start = as_utc(from_) if from_ is not None else None
    end = as_utc(to) if to is not None else None
    if start is not None and end is not None and start >= end:
        raise ValidationError("from must be earlier than to")
    rows = load_chart_rows(db, instrument_id, timeframe, start=start, end=end, limit=limit)
    return [serialize_candle(r, fx) for r in rows]


def check_chart_timeframe(timeframe: str, fx: bool) -> None:
    """422 for a timeframe the chart cannot build. Forex pairs keep the stored timeframes: their
    sessions do not start at 09:15 IST."""
    tf = parse_chart_timeframe(timeframe)
    if fx and not tf.stored:
        raise ValidationError(
            f"chart timeframe {timeframe!r} is for Indian instruments; a Forex pair uses "
            "1m, 3m, 5m, 15m, 30m, 60m or 1d",
            details={"timeframe": timeframe},
        )
