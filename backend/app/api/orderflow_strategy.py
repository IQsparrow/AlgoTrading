"""Rule documents checked against the order flow (docs/orderflow/API_DESIGN.md).

Analysis and alerts only. Nothing here opens a position or places an order.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.alerts.service import get_alerts
from app.api.deps import get_current_user, require_owner
from app.api.orderflow_feed import live_data
from app.api.orderflow_replay import engine_of
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.data.timeframes import INTERVAL_SECONDS
from app.db.base import get_db
from app.db.models import Strategy, StrategyVersion, User
from app.orderflow import history, preference, rules
from app.orderflow.collector import Collector, iso
from app.orderflow.flow import SECOND
from app.orderflow.rules import Check, Evaluation, Result
from app.orderflow.service import get_service
from app.orderflow.strategy_alert import Watched, watched
from app.orderflow.types import InstrumentSpec
from app.strategies.dsl import StrategyDSL
from app.strategies.orderflow import catalogue

router = APIRouter(prefix="/orderflow", tags=["orderflow strategies"])


@router.get("/strategy-conditions")
async def read_conditions(_: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    """Every figure an order-flow condition may use, with its parameters and limits."""
    return catalogue()


def mine(db: Session, user: User, version_id: str) -> Watched:
    version = db.get(StrategyVersion, version_id)
    strategy = None if version is None else db.get(Strategy, version.strategy_id)
    if strategy is None or strategy.user_id != user.id:
        raise NotFoundError("strategy version not found", details={"id": version_id})
    return watched(db, version_id)


def _number(spec: InstrumentSpec, value: Decimal | None) -> str | None:
    """As it was compared; an indicator's long tail is cut."""
    if value is None:
        return None
    digits = spec.price_precision + 2
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and -exponent > max(digits, spec.qty_precision):
        value = value.quantize(Decimal(1).scaleb(-digits))
    return f"{value:f}"


def _check(spec: InstrumentSpec, check: Check) -> dict[str, Any]:
    return {
        "path": check.path,
        "met": check.met,
        "value": _number(spec, check.value),
        "other": _number(spec, check.other),
        "why": check.why,
    }


def _result(spec: InstrumentSpec, result: Result) -> dict[str, Any]:
    return {
        "time": iso(result.start_ms),
        "known": iso(result.end_ms),
        "close": None if result.close is None else spec.price_text(result.close),
        "complete": result.complete,
        "in_session": result.in_session,
        "long_entry": result.long_entry,
        "long_exit": result.long_exit,
        "short_entry": result.short_entry,
        "short_exit": result.short_exit,
    }


async def gather(
    source: Collector, dsl: StrategyDSL, bars: int, db: Session | None
) -> tuple[rules.Facts, int, int]:
    """What the last finished bars of a document's timeframe rest on, and where they begin and end.
    With `db` the stored minutes are read as well."""
    spec, now = source.instrument, source.venue_now()
    assert spec is not None
    length = INTERVAL_SECONDS[dsl.context.timeframe] * SECOND
    # Up to the last minute the book's engines have read, so no figure changes afterwards.
    end = min(now, source.read_ms) if source.read_ms else now
    end -= end % length
    first = end - bars * length
    marks, events = rules.book_facts(source)
    since = rules.span(dsl, first, end)
    minutes = await history.minutes_of(source, since, end, db, spec)
    return rules.Facts(spec, minutes, marks, events), first, end


async def _read(
    source: Collector,
    about: dict[str, Any],
    db: Session,
    chosen: Watched,
    bars: int,
    at: datetime | None,
    stored: bool,
) -> dict[str, Any]:
    facts, first, end = await gather(source, chosen.dsl, bars, db if stored else None)
    spec = facts.spec

    def work() -> tuple[Evaluation, list[Check], Result | None]:
        found = rules.evaluate(chosen.dsl, facts, first, end)
        wanted = None if at is None else int(at.timestamp() * 1000)
        shown = next((r for r in found.results if r.start_ms == wanted), None)
        if shown is None and found.results:
            shown = found.results[-1]
        return found, [] if shown is None else found.checks(shown.start_ms), shown

    found, checks, shown = await run_in_threadpool(work)
    return {
        **about,
        "strategy": {
            "version_id": chosen.version_id,
            "version": chosen.version,
            "name": chosen.name,
            "timeframe": chosen.dsl.context.timeframe,
            "dsl": chosen.dsl.model_dump(mode="json"),
        },
        "bars": [_result(spec, r) for r in found.results],
        "shown": None if shown is None else iso(shown.start_ms),
        "checks": [_check(spec, c) for c in checks],
    }


@router.get("/instruments/{instrument_id}/strategy")
async def check_strategy(
    instrument_id: str,
    version_id: str,
    bars: int = Query(60, ge=1, le=200),
    at: AwareDatetime | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """When the rules of a saved version held on the last finished bars, and every condition at
    the bar that begins `at` (without it: the newest)."""
    chosen = await run_in_threadpool(mine, db, user, version_id)
    source, about = live_data(instrument_id)
    return await _read(source, about, db, chosen, bars, at, stored=True)


@router.get("/replays/{replay_id}/strategy")
async def check_strategy_in_replay(
    replay_id: str,
    version_id: str,
    bars: int = Query(60, ge=1, le=200),
    at: AwareDatetime | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    chosen = await run_in_threadpool(mine, db, user, version_id)
    source, about = engine_of(user, replay_id)
    return await _read(source, about, db, chosen, bars, at, stored=False)


class AlertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: str | None  # None: off


def _alert_view() -> dict[str, Any]:
    alert = get_service().strategy
    chosen = alert.watched
    return {
        "version_id": None if chosen is None else chosen.version_id,
        "version": None if chosen is None else chosen.version,
        "name": None if chosen is None else chosen.name,
        "checked": None if alert.checked_ms is None else iso(alert.checked_ms),
        "channels": [channel.name for channel in get_alerts().channels],
        "throttle_seconds": get_settings().alert_throttle_seconds,
        "raised": [
            {"at": iso(r.at_ms), "title": r.title, "body": r.body, "delivery": r.delivery}
            for r in list(alert.raised)[::-1]
        ],
    }


@router.get("/strategy-alert")
async def read_strategy_alert(_: User = Depends(get_current_user)) -> dict[str, Any]:
    return _alert_view()


@router.put("/strategy-alert")
async def save_strategy_alert(
    body: AlertIn, user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The one strategy version that alerts when its entry rules come to hold on the live feed."""
    chosen = (
        None
        if body.version_id is None
        else await run_in_threadpool(mine, db, user, body.version_id)
    )
    await run_in_threadpool(preference.save_strategy, db, body.version_id)
    get_service().strategy.watch(chosen)
    return _alert_view()
