"""Liquidity walls, their alerts, fair value gaps and structure (docs/orderflow/API_DESIGN.md).

Read only but for the owner's alert rules. A replay shows only what its own clock has reached.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.alerts.service import get_alerts
from app.api.deps import get_current_user, require_owner
from app.api.orderflow_feed import live_data
from app.api.orderflow_profile import Interval, bars_from
from app.api.orderflow_replay import engine_of
from app.core.config import get_settings
from app.db.base import get_db
from app.db.models import User
from app.orderflow import history, preference
from app.orderflow.alerts import AlertKind, Rules
from app.orderflow.collector import Collector, iso
from app.orderflow.flow import DAY, INTERVALS
from app.orderflow.profile import Minutes
from app.orderflow.service import get_service
from app.orderflow.structure import (
    Swing,
    absorptions,
    breaks,
    candles,
    divergences,
    gaps,
    swings,
)
from app.orderflow.types import InstrumentSpec
from app.orderflow.walls import (
    PERCENT,
    REACH,
    SIDES,
    Tally,
    Wall,
    WallEvent,
    concentration,
    distance,
    near,
)

router = APIRouter(prefix="/orderflow", tags=["orderflow walls"])

ABSORB_ROW = 10  # ticks in the price rows an absorption is looked for in
ABSORB_MOVE = 20  # ticks the price may go on
State = Literal["active", "ended", "all"]


def _tally(spec: InstrumentSpec, tally: Tally) -> dict[str, str]:
    return {
        "traded": spec.qty_text(tally.traded),
        "withdrawn": spec.qty_text(tally.withdrawn),
        "unexplained": spec.qty_text(tally.unexplained),
        "added": spec.qty_text(tally.added),
        "replenished": spec.qty_text(tally.replenished),
    }


def _away(spec: InstrumentSpec, ticks: float) -> str:
    return f"{float(spec.tick_size) * ticks:.{spec.price_precision}f}"


def _wall(source: Collector, spec: InstrumentSpec, wall: Wall) -> dict[str, Any]:
    def price(ticks: int | None) -> str | None:
        return None if ticks is None else spec.price_text(ticks)

    book = source.walls.last
    return {
        "number": wall.number,
        "side": wall.side,
        "price": price(wall.price),
        "qty": spec.qty_text(wall.qty),
        "start": spec.qty_text(wall.start),
        "peak": spec.qty_text(wall.peak),
        "since": iso(wall.since_ms),
        "since_known": wall.since_known,
        "seconds": wall.above_ms // 1000,
        "ended": None if wall.ended_ms is None else iso(wall.ended_ms),
        "end": wall.end,
        **_tally(spec, wall.total),
        "score": wall.score.total,
        "score_size": wall.score.size,
        "score_time": wall.score.time,
        "score_distance": wall.score.distance,
        "distance": None
        if wall.ended_ms is not None or book is None
        else _away(spec, distance(book.sample, wall.price)),
        "moved_from": price(wall.moved_from),
        "moved_to": price(wall.moved_to),
    }


def _event(spec: InstrumentSpec, event: WallEvent) -> dict[str, Any]:
    return {
        "number": event.number,
        "kind": event.kind.value,
        "at": iso(event.at_ms),
        "known": iso(event.known_ms),
        "wall": event.wall,
        "side": event.side,
        "price": spec.price_text(event.price),
        "qty": spec.qty_text(event.qty),
        "before": spec.qty_text(event.before),
        **_tally(spec, event.changes),
        "end": event.end,
        "from_price": None if event.from_price is None else spec.price_text(event.from_price),
    }


def _walls_answer(
    source: Collector, about: dict[str, Any], state: State, min_score: int
) -> dict[str, Any]:
    spec, walls = source.instrument, source.walls
    assert spec is not None
    standing = [] if state == "ended" else walls.confirmed
    ended = [] if state == "active" else list(walls.ended)[::-1]
    shown = sorted(standing, key=lambda w: -w.score.total) + ended
    around: dict[str, Any] = {}
    for side in SIDES:
        limit = walls.thresholds[side]
        share = None if walls.last is None else concentration(near(walls.last.sample, side)[1])
        around[side] = {
            "threshold": None if limit is None else spec.qty_text(round(limit)),
            "concentration": None if share is None else f"{100 * share:.1f}",
        }
    return {
        **about,
        "as_of": None if walls.last is None else iso(walls.last.start_ms + 1000),
        "reach": _away(spec, REACH),
        "percent": PERCENT,
        "around": around,
        "walls": [_wall(source, spec, w) for w in shown if w.score.total >= min_score],
        "events": [_event(spec, e) for e in list(walls.events)[:-201:-1]],
    }


@router.get("/instruments/{instrument_id}/walls")
async def read_walls(
    instrument_id: str,
    state: State = "all",
    min_score: int = Query(0, ge=0, le=100),
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Large resting orders near the price since the feed began, and what became of them."""
    return _walls_answer(*live_data(instrument_id), state, min_score)


@router.get("/replays/{replay_id}/walls")
async def read_replay_walls(
    replay_id: str,
    state: State = "all",
    min_score: int = Query(0, ge=0, le=100),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return _walls_answer(*engine_of(user, replay_id), state, min_score)


# --- structure ------------------------------------------------------------------------------------


def _structure_view(
    minutes: Minutes,
    spec: InstrumentSpec,
    first_ms: int,
    now_ms: int,
    length: int,
    each_side: int,
    least: int,
) -> dict[str, Any]:
    text = spec.price_text
    origin = first_ms - first_ms % DAY  # the trend needs bars from before the first one shown
    bars, rows = candles(minutes, origin, now_ms + 1, length, ABSORB_ROW)
    done = [bar for bar in bars if bar.end_ms <= now_ms]  # the running bar is only drawn
    if minutes.parts:
        first_ms = max(first_ms, minutes.parts[0].bar.start_ms // length * length)
    known = swings(done, each_side)

    def swing(s: Swing) -> dict[str, Any]:
        return {
            "kind": s.kind,
            "price": text(s.price),
            "at": iso(s.at_ms),
            "known": iso(s.known_ms),
            "complete": s.complete,
        }

    def price(ticks: int | None) -> str | None:
        return None if ticks is None else text(ticks)

    return {
        "bars": [
            {
                "time": iso(c.bar.start_ms),
                "open": price(c.bar.open),
                "high": price(c.bar.high),
                "low": price(c.bar.low),
                "close": price(c.bar.close),
                "complete": c.complete,
                "forming": c.end_ms > now_ms,
            }
            for c in bars
            if minutes.parts and c.bar.start_ms >= first_ms
        ],
        "gaps": [
            {
                "way": g.way,
                "low": text(g.low),
                "high": text(g.high),
                "at": iso(g.start_ms),
                "known": iso(g.known_ms),
                "state": g.state,
                "left_low": text(g.left[0]),
                "left_high": text(g.left[1]),
                "touched": None if g.touched_ms is None else iso(g.touched_ms),
                "filled": None if g.filled_ms is None else iso(g.filled_ms),
                "certain": g.certain,
            }
            for g in gaps(done, least)
            if g.state != "FILLED" or (g.filled_ms or 0) > first_ms
        ],
        "swings": [swing(s) for s in known if s.at_ms >= first_ms],
        "breaks": [
            {
                "kind": b.kind,
                "way": b.way,
                "price": text(b.price),
                "swing_at": iso(b.swing_ms),
                "at": iso(b.at_ms),
                "known": iso(b.known_ms),
                "complete": b.complete,
            }
            for b in breaks(done, known)
            if b.at_ms >= first_ms
        ],
        "divergences": [
            {
                "way": d.way,
                "first": swing(d.first),
                "second": swing(d.second),
                "known": iso(d.known_ms),
                "complete": d.complete,
            }
            for d in divergences(done, known)
            if d.first.at_ms >= first_ms
        ],
        "absorptions": [
            {
                "side": a.side,
                "low": text(a.row * ABSORB_ROW),
                "high": text((a.row + 1) * ABSORB_ROW - 1),
                "qty": spec.qty_text(a.qty),
                "moved": text(a.moved),
                "at": iso(a.at_ms),
                "known": iso(a.known_ms),
            }
            for a in absorptions(done, rows[: len(done)], ABSORB_ROW, ABSORB_MOVE)
            if a.at_ms >= first_ms
        ],
    }


async def _read_structure(
    source: Collector,
    about: dict[str, Any],
    db: Session | None,
    interval: Interval,
    limit: int,
    swing: int,
    min_gap: int,
) -> dict[str, Any]:
    spec, now, length = source.instrument, source.venue_now(), INTERVALS[interval]
    assert spec is not None
    first = bars_from(now, length, limit)
    minutes = await history.minutes_of(source, first - first % DAY, now + 1, db, spec)
    view = await run_in_threadpool(
        _structure_view, minutes, spec, first, now, length, swing, min_gap
    )
    return {**about, "interval": interval, "swing": swing, "min_gap": min_gap, **view}


@router.get("/instruments/{instrument_id}/structure")
async def read_structure(
    instrument_id: str,
    interval: Interval = "1m",
    limit: int = Query(300, ge=1, le=500),
    swing: int = Query(3, ge=1, le=20, description="bars on each side of a swing"),
    min_gap: int = Query(5, ge=1, le=10_000, description="smallest fair value gap, in ticks"),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fair value gaps, swings, BOS and CHoCH, divergence and absorption candidates, from finished
    bars only. `known`: when each could be known, which is later than when it happened."""
    source, about = live_data(instrument_id)
    return await _read_structure(source, about, db, interval, limit, swing, min_gap)


@router.get("/replays/{replay_id}/structure")
async def read_replay_structure(
    replay_id: str,
    interval: Interval = "1m",
    limit: int = Query(300, ge=1, le=500),
    swing: int = Query(3, ge=1, le=20),
    min_gap: int = Query(5, ge=1, le=10_000),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    source, about = engine_of(user, replay_id)
    return await _read_structure(source, about, None, interval, limit, swing, min_gap)


# --- alerts ---------------------------------------------------------------------------------------


class AlertsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool
    kinds: list[AlertKind] = Field(max_length=5)
    min_score: int = Field(ge=0, le=100)
    max_ticks: int = Field(ge=1, le=REACH)


def _alerts_view() -> dict[str, Any]:
    alerts = get_service().alerts
    rules = alerts.rules
    return {
        "on": rules.on,
        "kinds": list(rules.kinds),
        "min_score": rules.min_score,
        "max_ticks": rules.max_ticks,
        "channels": [channel.name for channel in get_alerts().channels],
        "throttle_seconds": get_settings().alert_throttle_seconds,
        "raised": [
            {"at": iso(r.at_ms), "title": r.title, "body": r.body, "delivery": r.delivery}
            for r in list(alerts.raised)[::-1]
        ],
    }


@router.get("/alerts")
async def read_alerts(_: User = Depends(get_current_user)) -> dict[str, Any]:
    return _alerts_view()


@router.put("/alerts")
async def save_alerts(
    body: AlertsIn, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The owner's rules for alerts about walls of the live feed. They place no order."""
    rules = Rules(body.on, tuple(dict.fromkeys(body.kinds)), body.min_score, body.max_ticks)
    await run_in_threadpool(preference.save_alerts, db, rules.text())
    get_service().alerts.rules = rules
    return _alerts_view()
