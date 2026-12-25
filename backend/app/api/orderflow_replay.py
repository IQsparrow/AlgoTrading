"""Replays of recorded OrderFlow data (docs/orderflow/API_DESIGN.md, section 2). Read only: a
replay has no order route and never touches the live feed.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.orderflow_feed import Interval, about_data, check_window, delta_answer
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.time import IST
from app.db.base import get_db
from app.db.models import OfInstrument, User
from app.orderflow import history
from app.orderflow.collector import iso
from app.orderflow.flow import DAY, Reset
from app.orderflow.recorded import WARM_TRADES_MS, parts
from app.orderflow.recorder import Limits
from app.orderflow.replay import ReplayEngine, Speed, Window, replays

router = APIRouter(prefix="/orderflow/replays", tags=["orderflow replay"])


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _by_day(first_ms: int, last_ms: int) -> Iterator[tuple[str, int, int]]:
    """A stretch of time cut at midnight in India."""
    while first_ms <= last_ms:
        local = datetime.fromtimestamp(first_ms / 1000, tz=IST)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        until = min(last_ms, _ms(midnight + timedelta(days=1)) - 1)
        yield f"{local:%Y-%m-%d}", first_ms, until
        first_ms = until + 1


@router.get("/days")
def list_days(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The days (IST) that can be replayed, newest first, and which parts of them were recorded.
    The running hour of a recording follows when it is over."""
    folder = Limits.of(get_settings()).folder
    days: list[dict[str, Any]] = []
    for venue, symbol in db.execute(
        select(OfInstrument.venue, OfInstrument.symbol).distinct().order_by(OfInstrument.symbol)
    ):
        found = history.contract(db, f"{venue}:{symbol}")
        assert found is not None
        row, spec = found
        spans: dict[str, list[tuple[int, int]]] = {}
        for part in parts(db, folder, row.id):
            for span in part.spans():
                for day, first, last in _by_day(*span):
                    spans.setdefault(day, []).append((first, last))
        days += [
            {
                "day": day,
                "instrument_id": spec.instrument_id,
                "symbol": spec.symbol,
                "source": spec.data_source,
                "simulated": spec.simulated,
                "from": iso(min(first for first, _ in mine)),
                "to": iso(max(last for _, last in mine)),
                "recorded": [[iso(first), iso(last)] for first, last in mine],
            }
            for day, mine in spans.items()
        ]
    days.sort(key=lambda d: d["day"], reverse=True)
    return {"days": days}


class OpenIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    instrument_id: str = Field(min_length=1, max_length=80)
    start: AwareDatetime = Field(alias="from")
    end: AwareDatetime = Field(alias="to")
    at: AwareDatetime | None = None


class ChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    playing: bool | None = None
    speed: Speed | None = None
    at: AwareDatetime | None = None


@router.post("")
async def open_replay(
    body: OpenIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Opens paused, at `at` or the beginning. It takes the place of the user's earlier one."""
    start, end = _ms(body.start), _ms(body.end)
    if not start < end or end - start > DAY:
        raise ValidationError("a replay covers up to 24 hours, and from must be before to")

    def window() -> Window:
        found = history.contract(db, body.instrument_id)
        if found is None:
            raise NotFoundError("nothing is recorded of this instrument")
        row, spec = found
        folder = Limits.of(get_settings()).folder
        earlier = min(start - start % DAY, start - WARM_TRADES_MS)
        mine = parts(db, folder, row.id, earlier, end)
        if not any(first <= end and last >= start for p in mine for first, last in p.spans()):
            raise NotFoundError("no finished recording lies in this time")
        return Window(spec, mine, start, end)

    replay = replays.open(str(user.id), await run_in_threadpool(window))
    await replay.seek(start if body.at is None else _ms(body.at))
    return replay.view()


@router.get("/{replay_id}")
async def read_replay(replay_id: str, user: User = Depends(get_current_user)) -> dict[str, Any]:
    return replays.get(str(user.id), replay_id).view()


@router.patch("/{replay_id}")
async def change_replay(
    replay_id: str, body: ChangeIn, user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """Play or pause, the speed, or another moment. Answers when that moment is loaded."""
    replay = replays.get(str(user.id), replay_id)
    if body.speed is not None:
        replay.speed = body.speed
    if body.playing is not None:
        replay.playing = body.playing
    if body.at is not None:
        await replay.seek(_ms(body.at))
    return replay.view()


@router.delete("/{replay_id}")
async def close_replay(replay_id: str, user: User = Depends(get_current_user)) -> dict[str, bool]:
    replays.close(str(user.id), replay_id)
    return {"closed": True}


def engine_of(user: User, replay_id: str) -> tuple[ReplayEngine, dict[str, Any]]:
    replay = replays.get(str(user.id), replay_id)
    engine = replay.current()
    if engine is None:
        raise NotFoundError("the replay is still loading")
    return engine, about_data(engine, replay.window.spec, "REPLAY")


@router.get("/{replay_id}/delta")
async def read_replay_delta(
    replay_id: str,
    interval: Interval = "1m",
    cvd: Reset = "session",
    window_minutes: int = Query(60, ge=1, le=1440),
    limit: int = Query(200, ge=1, le=500),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    check_window(interval, cvd, window_minutes)
    return delta_answer(*engine_of(user, replay_id), interval, cvd, window_minutes, limit)


@router.get("/{replay_id}/trades")
async def read_replay_trades(
    replay_id: str,
    limit: int = Query(50, ge=1, le=500),
    large: bool = False,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    engine, about = engine_of(user, replay_id)
    return {**about, "large": large, "trades": engine.trades(limit, large=large)}
