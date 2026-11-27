"""Outside signals for a paper deployment (D96): intake, queueing for the engine, settling.

An outside signal is a request, not an order. It is stored, placed on the bar it arrived in,
and decided by the engine at that bar's close with every risk check in force. Paper only.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import (
    Account,
    Candle,
    ExternalSignal,
    Instrument,
    PaperDeployment,
    User,
)
from app.signals.sources import ACTIONS, ENTER_SHORT, QueuedSignal, QueuedSignals
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, in_session

SOURCES = ("manual", "webhook", "telegram", "ai")
EXTERNAL = "external"
RULES = "rules"
PENDING, CONSUMED, IGNORED, EXPIRED = "PENDING", "CONSUMED", "IGNORED", "EXPIRED"
MAX_PER_MINUTE = 30  # per deployment; outside senders can loop
MAX_FUTURE = timedelta(seconds=5)
MAX_NOTE = 200


class TooManySignals(AppError):
    code = "TOO_MANY_SIGNALS"
    http_status = 429


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _owned_deployment(db: Session, user: User, deployment_id: str) -> PaperDeployment:
    dep = db.get(PaperDeployment, deployment_id)
    if dep is not None:
        account = db.get(Account, dep.account_id)
        if account is not None and account.user_id == user.id:
            return dep
    raise NotFoundError("deployment not found", details={"deployment_id": deployment_id})


def shorts_allowed(db: Session, dep: PaperDeployment) -> bool:
    """Same rule as rule-based shorts: FUT/OPT, or equity intraday. This paper engine trades
    equity as intraday (MIS), so only an index itself cannot be shorted."""
    instrument = db.get(Instrument, dep.instrument_id)
    if instrument is None:
        return False
    if dep.contract_mode == "continuous":
        return True
    return instrument.segment in ("FUT", "OPT", "EQ")


def rotate_token(db: Session, user: User, deployment_id: str) -> str:
    """Create a new webhook token. It is returned once; only its hash is stored."""
    dep = _owned_deployment(db, user, deployment_id)
    if dep.signal_source != EXTERNAL:
        raise ValidationError("this deployment takes its signals from the strategy rules")
    token = secrets.token_urlsafe(32)
    dep.signal_token_hash = hash_token(token)
    db.commit()
    return token


def revoke_token(db: Session, user: User, deployment_id: str) -> None:
    dep = _owned_deployment(db, user, deployment_id)
    dep.signal_token_hash = None
    db.commit()


def deployment_for_token(db: Session, token: str) -> PaperDeployment:
    dep = None
    if token:
        dep = db.scalar(
            select(PaperDeployment).where(PaperDeployment.signal_token_hash == hash_token(token))
        )
    if dep is None:
        raise NotFoundError("unknown signal address")
    return dep


def _accept(
    db: Session,
    dep: PaperDeployment,
    *,
    action: str,
    source: str,
    at: datetime | None,
    note: str,
    dedupe_key: str | None,
) -> ExternalSignal:
    if dep.signal_source != EXTERNAL:
        raise ValidationError("this deployment takes its signals from the strategy rules")
    if action not in ACTIONS:
        raise ValidationError(f"action must be one of {', '.join(ACTIONS)}")
    if source not in SOURCES:
        raise ValidationError(f"source must be one of {', '.join(SOURCES)}")
    if action == ENTER_SHORT and not shorts_allowed(db, dep):
        raise ValidationError("this deployment's instrument cannot be shorted")
    now = now_utc()
    received = now if at is None else as_utc(at)
    if received > now + MAX_FUTURE:
        raise ValidationError("a signal cannot be dated in the future")
    if dedupe_key is not None:
        dedupe_key = dedupe_key.strip()[:64] or None
    if dedupe_key is not None:
        existing = db.scalar(
            select(ExternalSignal).where(
                ExternalSignal.deployment_id == dep.id, ExternalSignal.dedupe_key == dedupe_key
            )
        )
        if existing is not None:
            return existing  # the same signal sent twice is one signal
    recent = db.scalar(
        select(func.count(ExternalSignal.id)).where(
            ExternalSignal.deployment_id == dep.id,
            ExternalSignal.created_at >= now - timedelta(minutes=1),
        )
    )
    if int(recent or 0) >= MAX_PER_MINUTE:
        raise TooManySignals(f"more than {MAX_PER_MINUTE} signals in a minute for this deployment")
    signal = ExternalSignal(
        deployment_id=dep.id,
        source=source,
        action=action,
        received_at=received,
        status=PENDING,
        note=note.strip()[:MAX_NOTE],
        dedupe_key=dedupe_key,
    )
    db.add(signal)
    db.commit()
    db.refresh(signal)
    return signal


def submit(
    db: Session,
    user: User,
    deployment_id: str,
    *,
    action: str,
    source: str = "manual",
    at: datetime | None = None,
    note: str = "",
    dedupe_key: str | None = None,
) -> ExternalSignal:
    dep = _owned_deployment(db, user, deployment_id)
    return _accept(db, dep, action=action, source=source, at=at, note=note, dedupe_key=dedupe_key)


def submit_by_token(
    db: Session, token: str, *, action: str, note: str = "", dedupe_key: str | None = None
) -> ExternalSignal:
    """Webhook intake. The time is always the server's clock: a sender cannot backdate."""
    dep = deployment_for_token(db, token)
    return _accept(
        db, dep, action=action, source="webhook", at=None, note=note, dedupe_key=dedupe_key
    )


def list_signals(
    db: Session, user: User, deployment_id: str, limit: int = 100
) -> list[ExternalSignal]:
    dep = _owned_deployment(db, user, deployment_id)
    return list(
        db.scalars(
            select(ExternalSignal)
            .where(ExternalSignal.deployment_id == dep.id)
            .order_by(ExternalSignal.received_at.desc())
            .limit(limit)
        )
    )


def last_bar_ts(db: Session, user: User, deployment_id: str) -> datetime | None:
    """Open time of the newest stored bar of the deployment's series, or None with no bars."""
    dep = _owned_deployment(db, user, deployment_id)
    newest = db.scalar(
        select(func.max(Candle.ts_utc)).where(
            Candle.instrument_id == dep.instrument_id, Candle.timeframe == dep.timeframe
        )
    )
    return None if newest is None else as_utc(newest)


WAITING_NOTE = (
    "No bar after this signal is stored yet. It is decided when newer bars arrive; "
    "to replay stored history, send the signal with a time inside that history."
)


def to_public(signal: ExternalSignal, newest_bar: datetime | None = None) -> dict[str, Any]:
    """`waiting_for_bars` marks a pending signal that cannot be decided from the stored bars: it
    fills at the open of the bar after its own, and that bar is not stored yet."""
    received = as_utc(signal.received_at)
    waiting = signal.status == PENDING and (newest_bar is None or received >= newest_bar)
    return {
        "id": signal.id,
        "deployment_id": signal.deployment_id,
        "source": signal.source,
        "action": signal.action,
        "received_at": received.isoformat(),
        "status": signal.status,
        "status_reason": signal.status_reason,
        "bar_ts": None if signal.bar_ts is None else as_utc(signal.bar_ts).isoformat(),
        "note": signal.note,
        "waiting_for_bars": waiting,
        "waiting_note": WAITING_NOTE if waiting else "",
        "last_bar_ts": None if newest_bar is None else newest_bar.isoformat(),
    }


def queue_for(
    db: Session, dep: PaperDeployment, dsl: StrategyDSL, bars: Sequence[Bar]
) -> tuple[QueuedSignals, list[ExternalSignal]] | None:
    """The engine's signal source for an external deployment, or None for a rules deployment."""
    if dep.signal_source != EXTERNAL:
        return None
    rows = list(
        db.scalars(
            select(ExternalSignal)
            .where(ExternalSignal.deployment_id == dep.id, ExternalSignal.status == PENDING)
            .order_by(ExternalSignal.received_at)
        )
    )
    queue = QueuedSignals(
        bars,
        [QueuedSignal(r.id, r.action, as_utc(r.received_at)) for r in rows],
        entries_allowed_at=lambda i: in_session(dsl, bars[i].ts),
    )
    return queue, rows


def settle(
    queue: QueuedSignals,
    rows: Sequence[ExternalSignal],
    bars: Sequence[Bar],
    *,
    cursor_before: datetime | None,
    cursor_after: datetime | None,
) -> None:
    """Give every signal whose bar has now been processed its final status. No commit here: the
    caller commits it together with the step's orders and events."""
    for row in rows:
        if row.id in queue.too_early:
            row.status, row.status_reason = EXPIRED, "received before the deployment's first bar"
            continue
        index = queue.bar_of[row.id]
        bar_ts = bars[index].ts
        row.bar_ts = bar_ts
        if cursor_before is not None and bar_ts <= cursor_before:
            row.status, row.status_reason = EXPIRED, "its bar had already been processed"
        elif cursor_after is None or bar_ts > cursor_after:
            continue  # its bar has not closed yet
        elif row.id in queue.used:
            row.status = CONSUMED
            row.status_reason = "decided at its bar's close; see orders and risk events"
        elif row.id in queue.outside_session:
            row.status, row.status_reason = IGNORED, "outside the strategy's entry session"
        else:
            row.status = IGNORED
            row.status_reason = "not applicable to the position at its bar"
