"""Outside signals for MT5 bots (D155, docs/29 section 17).

A signal is a request, never an order. It can only say "enter long", "enter short" or "exit" to
the one bot it was sent to; it names no symbol, price or size. The bot decides at the close of
the bar the signal arrived in, with its own stop, target, lots and limits, and the order then
goes through `orders.place` like every other order. A signal that was not decided at that bar is
dropped: nothing fires late.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import as_utc
from app.db.models import Mt5Deployment, Mt5Signal

RULES = "rules"
EXTERNAL = "external"
SIGNAL_SOURCES = (RULES, EXTERNAL)
ENTER_LONG = "ENTER_LONG"
ENTER_SHORT = "ENTER_SHORT"
EXIT = "EXIT"
ACTIONS = (ENTER_LONG, ENTER_SHORT, EXIT)
SOURCES = ("telegram",)
MAX_PER_MINUTE = 6
MAX_NOTE = 200
SWITCH_OFF = "outside signals are switched off at the server (MT5_SIGNALS_ENABLED)"

# What happened to a request when it was handed in.
QUEUED = "queued"
DUPLICATE = "duplicate"
REFUSED = "refused"
NOT_RUNNING = "not_running"
RATE_LIMITED = "rate_limited"


@dataclass(frozen=True)
class Handed:
    outcome: str
    detail: str = ""
    signal_id: str | None = None


def enabled() -> bool:
    return get_settings().mt5_signals_enabled


def is_external(dep: Mt5Deployment) -> bool:
    return dep.signal_source == EXTERNAL


def submit(
    db: Session,
    dep: Mt5Deployment,
    *,
    action: str,
    source: str,
    dedupe_key: str,
    note: str,
    now: datetime,
) -> Handed:
    """Queue one request for an outside-signal bot. The time is the server's, never the sender's."""
    if action not in ACTIONS or source not in SOURCES:
        return Handed(REFUSED, "not one of the three actions")
    if not is_external(dep):
        return Handed(REFUSED, "this bot takes its entries from the strategy rules")
    if not enabled():
        return Handed(REFUSED, SWITCH_OFF)
    key = dedupe_key.strip()[:80]
    existing = db.scalar(
        select(Mt5Signal).where(Mt5Signal.deployment_id == dep.id, Mt5Signal.dedupe_key == key)
    )
    if existing is not None:
        return Handed(DUPLICATE, "this message already gave a signal", existing.id)
    if dep.status != "running":
        return Handed(NOT_RUNNING, f"the bot is {dep.status}; the signal is dropped")
    recent = db.scalar(
        select(func.count(Mt5Signal.id)).where(
            Mt5Signal.deployment_id == dep.id,
            Mt5Signal.received_at >= now - timedelta(minutes=1),
        )
    )
    if int(recent or 0) >= MAX_PER_MINUTE:
        return Handed(RATE_LIMITED, f"more than {MAX_PER_MINUTE} signals in a minute for this bot")
    signal = Mt5Signal(
        deployment_id=dep.id,
        action=action,
        source=source,
        dedupe_key=key,
        note=note.strip()[:MAX_NOTE],
        status="queued",
        received_at=now,
    )
    db.add(signal)
    db.commit()
    return Handed(QUEUED, "", signal.id)


@dataclass
class Asked:
    """The requests that belong to one bar: which actions were asked, and the rows to settle."""

    signals: list[Mt5Signal]

    def wants(self, action: str) -> bool:
        return any(s.action == action for s in self.signals)

    def __bool__(self) -> bool:
        return bool(self.signals)


def take(db: Session, dep: Mt5Deployment, bar_open: datetime, now: datetime) -> Asked:
    """The queued requests that arrived since this bar opened. An older one is dropped here: its
    bar has passed (the bot was paused, in a gap, or the market was closed)."""
    waiting = list(
        db.scalars(
            select(Mt5Signal)
            .where(Mt5Signal.deployment_id == dep.id, Mt5Signal.status == "queued")
            .order_by(Mt5Signal.received_at)
        )
    )
    fresh: list[Mt5Signal] = []
    for signal in waiting:
        if as_utc(signal.received_at) < bar_open:
            _close(signal, "expired", "its bar had passed; nothing is acted on late", now)
        else:
            fresh.append(signal)
    return Asked(fresh)


def settle(
    asked: Asked,
    *,
    acted: str | None,
    detail: str,
    decision_id: str | None,
    now: datetime,
) -> None:
    """Mark every request of the bar: the ones for the action that was acted on are `taken`,
    the others `not_taken` with the reason."""
    for signal in asked.signals:
        if acted is not None and signal.action == acted:
            _close(signal, "taken", detail, now, decision_id)
        else:
            _close(signal, "not_taken", detail, now, decision_id)


def drop_queued(db: Session, dep: Mt5Deployment, why: str, now: datetime) -> None:
    """A bot that pauses or stops answers none of its waiting requests."""
    for signal in db.scalars(
        select(Mt5Signal).where(Mt5Signal.deployment_id == dep.id, Mt5Signal.status == "queued")
    ):
        _close(signal, "expired", why, now)


def _close(
    signal: Mt5Signal, status: str, detail: str, now: datetime, decision_id: str | None = None
) -> None:
    signal.status = status
    signal.detail = detail[:200]
    signal.settled_at = now
    signal.decision_id = decision_id


def to_public(signal: Mt5Signal) -> dict[str, str | None]:
    return {
        "id": signal.id,
        "action": signal.action,
        "source": signal.source,
        "note": signal.note,
        "status": signal.status,
        "detail": signal.detail,
        "received_at": as_utc(signal.received_at).isoformat(),
        "settled_at": None if signal.settled_at is None else as_utc(signal.settled_at).isoformat(),
    }


def list_public(db: Session, dep: Mt5Deployment, limit: int = 50) -> list[dict[str, str | None]]:
    rows = db.scalars(
        select(Mt5Signal)
        .where(Mt5Signal.deployment_id == dep.id)
        .order_by(Mt5Signal.received_at.desc())
        .limit(limit)
    )
    return [to_public(row) for row in rows]
