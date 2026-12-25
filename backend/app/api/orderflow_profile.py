"""Volume profile, VWAP and developing point of control (docs/orderflow/API_DESIGN.md).

The live feed's minutes in memory are joined with the stored ones before them, so a restart does
not cut the day. A replay shows only what its own clock has reached. No order route.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BeforeValidator
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.orderflow_feed import live_data
from app.api.orderflow_replay import engine_of
from app.core.errors import NotFoundError, ValidationError
from app.db.base import get_db
from app.db.models import User
from app.orderflow import history
from app.orderflow.collector import Collector, iso
from app.orderflow.flow import DAY, INTERVALS, MINUTE
from app.orderflow.profile import (
    VALUE_PERCENT,
    Average,
    Minutes,
    Point,
    cut,
    points,
    profile,
)
from app.orderflow.types import InstrumentSpec

router = APIRouter(prefix="/orderflow", tags=["orderflow profile"])

MAX_ROWS = 2_000
MAX_ANCHOR_MS = 2 * DAY  # how far back an anchor may lie
Size = Annotated[Literal[1, 2, 5, 10, 20, 50, 100], BeforeValidator(int)]
Interval = Literal["1m", "3m", "5m", "15m", "30m", "1h"]
Moment = datetime | None


def _ms(moment: datetime, name: str) -> int:
    if moment.tzinfo is None:
        raise ValidationError(f"{name} needs a time zone, for example 2026-12-25T10:00:00Z")
    return int(moment.timestamp() * 1000)


def _span(start: Moment, end: Moment, now_ms: int) -> tuple[int, int]:
    """The chosen range up to now; without one the venue's day, from 00:00 UTC."""
    last = now_ms if end is None else min(_ms(end, "to") - 1, now_ms)  # `to` itself is outside
    first = last - last % DAY if start is None else _ms(start, "from")
    if not first < last:
        raise ValidationError("from must be before to, and not in the future")
    if last - first > DAY:
        raise ValidationError("a profile covers up to 24 hours")
    return cut(first, last + 1)


def _average(spec: InstrumentSpec, average: Average | None) -> str | None:
    if average is None or not average.volume:
        return None
    value = Decimal(average.amount) * spec.tick_size / average.volume
    return f"{value:.{spec.price_precision + 2}f}"


def _profile_view(
    minutes: Minutes, spec: InstrumentSpec, span: tuple[int, int], now_ms: int, size: int
) -> dict[str, Any]:
    found = profile(minutes.between(*span), size)
    if len(found.rows) > MAX_ROWS:
        raise ValidationError(f"more than {MAX_ROWS} price rows; choose a larger price row")
    bar, text = found.bar, spec.price_text
    return {
        "from": iso(span[0]),
        "to": iso(min(span[1], now_ms)),
        "row": text(size),
        "complete": minutes.whole(*span),
        "volume": spec.qty_text(bar.volume),
        "buy": spec.qty_text(bar.buy),
        "sell": spec.qty_text(bar.sell),
        "trades": bar.trades,
        "high": None if bar.high is None else text(bar.high),
        "low": None if bar.low is None else text(bar.low),
        "close": None if bar.close is None else text(bar.close),
        "vwap": _average(spec, found.average),
        "poc": None if found.poc is None else text(found.poc * size),
        "value_percent": VALUE_PERCENT,
        "val": None if found.value is None else text(found.value[0] * size),
        "vah": None if found.value is None else text((found.value[1] + 1) * size - 1),
        "rows": [
            {"price": text(row * size), "buy": spec.qty_text(buy), "sell": spec.qty_text(sell)}
            for row, (buy, sell) in sorted(found.rows.items())
        ],
    }


def bars_from(now_ms: int, interval_ms: int, limit: int) -> int:
    """The start of the first bar: `limit` bars, and not more than a day."""
    newest = now_ms - now_ms % interval_ms
    return newest - (min(limit, DAY // interval_ms) - 1) * interval_ms


def _anchor(anchor: Moment, now_ms: int) -> int | None:
    if anchor is None:
        return None
    at = _ms(anchor, "anchor")
    if not now_ms - MAX_ANCHOR_MS <= at <= now_ms:
        raise ValidationError("the anchor must lie in the last 48 hours")
    return at - at % MINUTE


def _point_view(spec: InstrumentSpec, point: Point, size: int, now_ms: int, length: int) -> Any:
    bar, text = point.bar, spec.price_text
    return {
        "time": iso(bar.start_ms),
        "open": None if bar.open is None else text(bar.open),
        "high": None if bar.high is None else text(bar.high),
        "low": None if bar.low is None else text(bar.low),
        "close": None if bar.close is None else text(bar.close),
        "volume": spec.qty_text(bar.volume),
        "complete": point.complete,
        "forming": bar.start_ms + length > now_ms,
        "vwap": _average(spec, point.vwap),
        "poc": None if point.poc is None else text(point.poc * size),
        "session_complete": point.session_complete,
        "anchored": _average(spec, point.anchored),
        "anchored_complete": point.anchored_complete,
    }


def _indicator_view(
    minutes: Minutes,
    spec: InstrumentSpec,
    first_ms: int,
    now_ms: int,
    length: int,
    size: int,
    anchor_ms: int | None,
) -> dict[str, Any]:
    if minutes.parts:  # no empty bars from before anything is known
        known = minutes.parts[0].bar.start_ms
        first_ms = max(first_ms, known - known % length)
    found = points(minutes, first_ms, now_ms + 1, length, size, anchor_ms) if minutes.parts else ()
    return {
        "row": spec.price_text(size),
        "anchor": None if anchor_ms is None else iso(anchor_ms),
        "bars": [_point_view(spec, point, size, now_ms, length) for point in found],
    }


async def _read_profile(
    source: Collector,
    spec: InstrumentSpec,
    db: Session | None,
    start: Moment,
    end: Moment,
    row: int,
) -> dict[str, Any]:
    now = source.venue_now()
    span = _span(start, end, now)
    minutes = await history.minutes_of(source, *span, db, spec)
    return await run_in_threadpool(_profile_view, minutes, spec, span, now, row)


async def _read_indicators(
    source: Collector,
    spec: InstrumentSpec,
    db: Session | None,
    interval: Interval,
    limit: int,
    row: int,
    anchor: Moment,
) -> dict[str, Any]:
    now, length = source.venue_now(), INTERVALS[interval]
    first, anchor_ms = bars_from(now, length, limit), _anchor(anchor, now)
    origin = first - first % DAY
    start = origin if anchor_ms is None else min(origin, anchor_ms)
    minutes = await history.minutes_of(source, start, now + 1, db, spec)
    view = await run_in_threadpool(
        _indicator_view, minutes, spec, first, now, length, row, anchor_ms
    )
    return {"interval": interval, **view}


@router.get("/instruments/{instrument_id}/volume-profile")
async def read_profile(
    instrument_id: str,
    start: Moment = Query(None, alias="from"),
    end: Moment = Query(None, alias="to"),
    row: Size = 10,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Volume at each price over a range of up to 24 hours, cut to whole minutes. Without a range:
    today, from 00:00 UTC. While the feed does not run, a range of stored minutes can be read."""
    try:
        source, about = live_data(instrument_id)
    except NotFoundError:
        if start is None or end is None:
            raise
    else:
        assert source.instrument is not None
        return {**about, **await _read_profile(source, source.instrument, db, start, end, row)}
    span = _span(start, end, _ms(end, "to"))
    parts, spec = await run_in_threadpool(history.parts, db, instrument_id, None, *span)
    if spec is None:
        raise NotFoundError("nothing is recorded of this instrument")
    minutes = Minutes(parts, open_end=False)
    return {
        "instrument_id": instrument_id,
        "source": spec.data_source,
        "simulated": spec.simulated,
        "mode": "HISTORICAL",
        **await run_in_threadpool(_profile_view, minutes, spec, span, span[1], row),
    }


@router.get("/instruments/{instrument_id}/indicators")
async def read_indicators(
    instrument_id: str,
    interval: Interval = "1m",
    limit: int = Query(300, ge=1, le=500),
    row: Size = 10,
    anchor: Moment = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Bars of up to a day with the day's VWAP and point of control as they were at the end of
    each bar, and the VWAP since `anchor`."""
    source, about = live_data(instrument_id)
    assert source.instrument is not None
    found = await _read_indicators(source, source.instrument, db, interval, limit, row, anchor)
    return {**about, **found}


@router.get("/replays/{replay_id}/volume-profile")
async def read_replay_profile(
    replay_id: str,
    start: Moment = Query(None, alias="from"),
    end: Moment = Query(None, alias="to"),
    row: Size = 10,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    source, about = engine_of(user, replay_id)
    assert source.instrument is not None
    return {**about, **await _read_profile(source, source.instrument, None, start, end, row)}


@router.get("/replays/{replay_id}/indicators")
async def read_replay_indicators(
    replay_id: str,
    interval: Interval = "1m",
    limit: int = Query(300, ge=1, le=500),
    row: Size = 10,
    anchor: Moment = None,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    source, about = engine_of(user, replay_id)
    assert source.instrument is not None
    found = await _read_indicators(source, source.instrument, None, interval, limit, row, anchor)
    return {**about, **found}
