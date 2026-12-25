"""OrderFlow recordings: the switch, what is stored, and reading it back (docs/orderflow).

Everything read here was recorded earlier, so every answer says HISTORICAL. No order route.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, BeforeValidator, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.db.base import get_db
from app.db.models import (
    OfFile,
    OfHeatmapMinute,
    OfInstrument,
    OfMinute,
    OfQualityEvent,
    OfRecording,
    User,
)
from app.orderflow import history, preference
from app.orderflow.collector import iso
from app.orderflow.flow import DAY, INTERVALS
from app.orderflow.footprint import Mark
from app.orderflow.recorder import Keep, Limits, storage
from app.orderflow.service import get_service
from app.orderflow.stream import column_view
from app.orderflow.types import InstrumentSpec

router = APIRouter(prefix="/orderflow", tags=["orderflow recordings"])

MAX_ROWS = 2_000  # price rows of one footprint answer; `next_from` opens the rest
MAX_COLUMNS = 600
# A choice of numbers in the address arrives as text, which Literal alone would refuse.
Size = Annotated[Literal[1, 2, 5, 10, 20, 50, 100], BeforeValidator(int)]
Seconds = Annotated[Literal[1, 60], BeforeValidator(int)]


def _iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    if moment.tzinfo is None:  # SQLite forgets the zone; everything stored is UTC
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat(timespec="milliseconds")


# --- recordings -----------------------------------------------------------------------------------


def _sessions(db: Session, limit: int) -> list[dict[str, Any]]:
    rows = db.execute(
        select(OfRecording, OfInstrument)
        .join(OfInstrument, OfInstrument.id == OfRecording.instrument_id)
        .order_by(OfRecording.started_at.desc())
        .limit(limit)
    ).all()
    ids = [recording.id for recording, _ in rows]

    def by_session(table: Any, *columns: Any) -> dict[str, list[int]]:
        found = db.execute(
            select(table.session_id, *columns)
            .where(table.session_id.in_(ids))
            .group_by(table.session_id)
        )
        return {row[0]: [int(x or 0) for x in row[1:]] for row in found}

    files = by_session(OfFile, func.count(), func.sum(OfFile.bytes), func.sum(OfFile.rows))
    minutes = by_session(OfMinute, func.count(), func.sum(OfMinute.trades))
    heat = by_session(OfHeatmapMinute, func.sum(OfHeatmapMinute.known_seconds))
    faults = by_session(OfQualityEvent, func.count())
    return [
        {
            "id": recording.id,
            "instrument_id": f"{instrument.venue}:{instrument.symbol}",
            "source": instrument.data_source,
            "simulated": instrument.simulated,
            "status": recording.status,
            "started_at": _iso(recording.started_at),
            "ended_at": _iso(recording.ended_at),
            "end_reason": recording.end_reason,
            "pinned": recording.pinned,
            "files": files.get(recording.id, [0])[0],
            "file_bytes": files.get(recording.id, [0, 0])[1],
            "events": files.get(recording.id, [0, 0, 0])[2],
            "minutes": minutes.get(recording.id, [0])[0],
            "trades": minutes.get(recording.id, [0, 0])[1],
            "book_seconds": heat.get(recording.id, [0])[0],
            "faults": faults.get(recording.id, [0])[0],
        }
        for recording, instrument in rows
    ]


async def _recordings(db: Session, limit: int = 50) -> dict[str, Any]:
    service = get_service()
    return {
        "on": service.recording,
        "current": None if service.recorder is None else service.recorder.view(),
        "recordings": await run_in_threadpool(_sessions, db, limit),
    }


@router.get("/recordings")
async def list_recordings(
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The newest first. `current` is the running one, or the last one if it failed."""
    return await _recordings(db, limit)


@router.post("/recordings")
async def start_recording(
    _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Record the running feed, and every feed started later, until it is switched off."""
    settings = get_settings()
    if not settings.orderflow_enabled:
        raise ValidationError("OrderFlow is turned off on this server (ORDERFLOW_ENABLED)")
    disk = await run_in_threadpool(storage, Limits.of(settings))
    if disk["state"] == "stop":
        raise ValidationError(
            f"only {disk['free_bytes'] / 1e9:.1f} GB of disk space is left; recording needs "
            f"{disk['stop_below_bytes'] / 1e9:.0f} GB"
        )
    await run_in_threadpool(preference.save_recording, db, True)
    await get_service().record(True)
    return await _recordings(db)


@router.post("/recordings/stop")
async def stop_recording(
    _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    await run_in_threadpool(preference.save_recording, db, False)
    await get_service().record(False)
    return await _recordings(db)


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pinned: bool


@router.put("/recordings/{recording_id}/pin")
def pin_recording(
    recording_id: str, body: PinIn, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The daily clean-up leaves a pinned recording alone."""
    row = _recording(db, recording_id)
    row.pinned = body.pinned
    db.commit()
    return {"id": row.id, "pinned": row.pinned}


def _recording(db: Session, recording_id: str) -> OfRecording:
    row = db.get(OfRecording, recording_id)
    if row is None:
        raise NotFoundError("no such recording")
    return row


@router.get("/recordings/{recording_id}/faults")
def recording_faults(
    recording_id: str,
    limit: int = Query(200, ge=1, le=500),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """What went wrong while it ran, newest first."""
    _recording(db, recording_id)
    rows = db.scalars(
        select(OfQualityEvent)
        .where(OfQualityEvent.session_id == recording_id)
        .order_by(OfQualityEvent.started_ms.desc(), OfQualityEvent.number.desc())
        .limit(limit)
    )
    return {
        "id": recording_id,
        "faults": [
            {
                "number": row.number,
                "kind": row.kind,
                "detail": row.detail,
                "state": row.state,
                "started_at": iso(row.started_ms),
                "ended_at": None if row.ended_ms is None else iso(row.ended_ms),
                "seconds": None
                if row.ended_ms is None
                else round((row.ended_ms - row.started_ms) / 1000, 1),
                "from_id": row.from_id,
                "to_id": row.to_id,
                "repeats": row.repeats,
            }
            for row in rows
        ],
    }


@router.get("/health")
async def read_health(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Feed, recorder, disk and how long things are kept."""
    settings, service = get_settings(), get_service()
    view = service.view(1)

    def stored() -> dict[str, Any]:
        files, size = db.execute(select(func.count(), func.sum(OfFile.bytes))).one()
        tables = ("of_minutes", "of_heatmap_minutes")
        on_postgres = db.get_bind().dialect.name == "postgresql"
        return {
            "files": files,
            "file_bytes": int(size or 0),
            # With indexes, as the database itself counts it.
            "database_bytes": sum(
                int(db.scalar(select(func.pg_total_relation_size(name))) or 0) for name in tables
            )
            if on_postgres
            else None,
        }

    keep = Keep.of(settings)
    return {
        "feed": {
            "running": view["running"],
            "status": view["status"],
            "reason": view["reason"],
            "health": view["health"],
        },
        "recording": {
            "on": service.recording,
            "current": None if service.recorder is None else service.recorder.view(),
        },
        "disk": await run_in_threadpool(storage, Limits.of(settings)),
        "stored": await run_in_threadpool(stored),
        "keep_days": {"raw": keep.raw, "heatmap": keep.heatmap, "totals": keep.totals},
    }


# --- reading it back ------------------------------------------------------------------------------


def _range(start: datetime, end: datetime, longest_ms: int = DAY) -> tuple[int, int]:
    if start.tzinfo is None or end.tzinfo is None:
        raise ValidationError("from and to need a time zone, for example 2026-12-25T10:00:00Z")
    first, last = (int(x.timestamp() * 1000) for x in (start, end))
    if not first < last:
        raise ValidationError("from must be before to")
    if last - first > longest_ms:
        raise ValidationError(f"at most {longest_ms // 3_600_000} hours can be read at once")
    return first, last


def _stored(db: Session, instrument_id: str) -> tuple[str, InstrumentSpec, dict[str, Any]]:
    found = history.contract(db, instrument_id)
    if found is None:
        raise NotFoundError("nothing is recorded of this instrument")
    row, spec = found
    return (
        row.id,
        spec,
        {
            "instrument_id": instrument_id,
            "source": spec.data_source,
            "simulated": spec.simulated,
            "mode": "HISTORICAL",
        },
    )


def _steps(spec: InstrumentSpec, qty: Decimal) -> int:
    return int((qty / spec.step_size).to_integral_value(ROUND_CEILING))


@router.get("/instruments/{instrument_id}/history/footprint")
def read_footprint(
    instrument_id: str,
    start: datetime = Query(alias="from"),
    end: datetime = Query(alias="to"),
    interval: Literal["1m", "3m", "5m", "15m", "30m", "1h"] = "1m",
    row: Size = 10,
    ratio: int = Query(3, ge=2, le=10),
    min_qty: Decimal = Query(Decimal(0), ge=0, le=1_000_000),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Stored bars with what traded at each price, oldest first. A bar that was not recorded and
    a quiet time that is not proven quiet are left out."""
    first, last = _range(start, end)
    key, spec, about = _stored(db, instrument_id)
    length = INTERVALS[interval]
    bars: list[dict[str, Any]] = []
    rows, next_from = 0, None
    text: Callable[[int], str] = spec.price_text
    for stored in history.footprint(
        db, key, first, last, length, row, ratio, _steps(spec, min_qty)
    ):
        bar = stored.foot.bar
        if bars and rows + len(stored.foot.rows) > MAX_ROWS:
            next_from = iso(bar.start_ms)
            break
        rows += len(stored.foot.rows)
        bars.append(
            {
                "time": iso(bar.start_ms),
                **{
                    name: None if (at := getattr(bar, name)) is None else text(at)
                    for name in ("open", "high", "low", "close")
                },
                "buy": spec.qty_text(bar.buy),
                "sell": spec.qty_text(bar.sell),
                "volume": spec.qty_text(bar.volume),
                "delta": ("-" if bar.delta < 0 else "") + spec.qty_text(abs(bar.delta)),
                "trades": bar.trades,
                "complete": stored.complete,
                "poc": None if stored.foot.poc is None else text(stored.foot.poc * row),
                "rows": [
                    {
                        "price": text(r.row * row),
                        "buy": spec.qty_text(r.buy),
                        "sell": spec.qty_text(r.sell),
                        "marks": [m.name for m in Mark if r.marks & m],
                    }
                    for r in stored.foot.rows
                ],
            }
        )
    return {
        **about,
        "interval": interval,
        "row": text(row),
        "bars": bars,
        "next_from": next_from,
    }


@router.get("/instruments/{instrument_id}/history/heatmap")
def read_heatmap(
    instrument_id: str,
    start: datetime = Query(alias="from"),
    end: datetime = Query(alias="to"),
    seconds: Seconds = 60,
    value: history.Value = "average",
    row: Size = 5,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Stored columns in the form of the live heatmap. By the second (`value` does not apply), or
    by the minute with the average or largest quantity. Unproven times have no column."""
    first, last = _range(start, end)
    key, _spec, about = _stored(db, instrument_id)
    if seconds == 1:
        columns = [
            column_view(c, row) for c in history.heat_seconds(db, key, first, last, MAX_COLUMNS + 1)
        ]
    else:
        columns = [
            {**column_view(c, row), "known_seconds": known}
            for c, known in history.heat_minutes(db, key, first, last, MAX_COLUMNS + 1, value)
        ]
    more = len(columns) > MAX_COLUMNS
    return {
        **about,
        "seconds": seconds,
        "value": None if seconds == 1 else value,
        "row_ticks": row,
        "columns": columns[:MAX_COLUMNS],
        "next_from": iso(columns[MAX_COLUMNS]["t"]) if more else None,
    }


@router.get("/instruments/{instrument_id}/history/trades")
def read_trades(
    instrument_id: str,
    start: datetime = Query(alias="from"),
    end: datetime = Query(alias="to"),
    after: int = Query(0, ge=0, description="only trades with a larger number"),
    min_qty: Decimal = Query(Decimal(0), ge=0, le=1_000_000),
    limit: int = Query(500, ge=1, le=2_000),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Every stored trade once, oldest first, from finished files: the running hour is not in
    them yet. `backfilled`: fetched later from the venue's history."""
    first, last = _range(start, end)
    key, spec, about = _stored(db, instrument_id)
    folder: Path = Limits.of(get_settings()).folder
    found = history.trades(db, folder, key, first, last, limit, after, _steps(spec, min_qty))
    return {
        **about,
        "trades": [
            {
                "trade_id": t.trade_id,
                "time": iso(t.exchange_ts_ms),
                "price": spec.price_text(t.price),
                "qty": spec.qty_text(t.qty),
                "side": t.aggressor,
                "backfilled": t.trade_id in found.backfilled,
            }
            for t in found.trades
        ],
        "next_after": found.trades[-1].trade_id if len(found.trades) == limit else None,
    }
