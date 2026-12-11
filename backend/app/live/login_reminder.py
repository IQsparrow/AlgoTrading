"""Daily Telegram reminder for the owner's Flattrade browser login (I-2).

The owner logs in by hand. This module sends only fixed text and an optional public app link to
the Connections screen; it never contains a token, a secret or a query string.

What was sent is stored per IST trading day and slot (table `login_reminder_sends`), so a restart
never sends a slot twice. A slot is sent only in the ten minutes after its time: a backend started
later sends nothing for the slots it missed and does not record them. The decision itself is the
pure function `decide`; the async loop only reads the clock, the session state and the store.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from typing import Protocol
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.alerts.service import AlertEvent, get_alerts
from app.core.config import Settings
from app.core.sessions import is_trading_day
from app.core.time import now_utc, to_ist
from app.db.models import LoginReminderSend

logger = logging.getLogger(__name__)

SLOTS = ("08:45", "09:10", "09:30")
CONNECTED = "connected"  # the slot value stored for the once-a-day "connected" message
SLOT_WINDOW = timedelta(minutes=10)
POLL_SECONDS = 30


class _Alerts(Protocol):
    def submit(self, event: AlertEvent) -> bool: ...


def _parse_slot(slot: str) -> tuple[int, int] | None:
    try:
        hour_text, minute_text = slot.split(":")
        hour, minute = int(hour_text), int(minute_text)
    except ValueError:
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return hour, minute


def slot_due(local: datetime, slot: str) -> bool:
    """True from the slot's time until SLOT_WINDOW after it (local is an IST datetime)."""
    parsed = _parse_slot(slot)
    if parsed is None:
        return False
    target = local.replace(hour=parsed[0], minute=parsed[1], second=0, microsecond=0)
    return target <= local < target + SLOT_WINDOW


def reminder_slots(settings: Settings) -> tuple[str, ...]:
    """The fixed slots; a valid LOGIN_REMINDER_AT_IST outside them replaces the first one."""
    configured = (settings.login_reminder_at_ist or "").strip()
    parsed = _parse_slot(configured) if configured and configured not in SLOTS else None
    if parsed is not None:
        hour, minute = parsed
        return tuple(sorted({f"{hour:02d}:{minute:02d}", *SLOTS[1:]}))
    return SLOTS


def decide(
    now: datetime,
    *,
    trading_day: Callable[[date], bool],
    connected: bool,
    already_sent: Iterable[str],
    slots: tuple[str, ...] = SLOTS,
) -> tuple[date, tuple[str, ...]]:
    """What to send now: the IST day and the slot values to send (reminder slots or CONNECTED).

    Pure: no clock, no DB, no network. `already_sent` holds the slot values stored for that day.
    """
    local = to_ist(now)
    day = local.date()
    if not trading_day(day):
        return day, ()
    sent = set(already_sent)
    if connected:
        reminded = any(slot in sent for slot in slots)
        if reminded and CONNECTED not in sent:
            return day, (CONNECTED,)
        return day, ()
    return day, tuple(slot for slot in slots if slot not in sent and slot_due(local, slot))


def connections_link(public_app_url: str) -> str:
    """The app's Connections page from PUBLIC_APP_URL: scheme, host, port and path only."""
    if not public_app_url:
        return ""
    parts = urlsplit(public_app_url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        return ""
    netloc = f"{host}:{port}" if port else host
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{netloc}{path}/#/connections"


def build_event(slot: str, settings: Settings) -> AlertEvent:
    if slot == CONNECTED:
        return AlertEvent(
            kind="FLATTRADE_CONNECTED",
            subject="flattrade",
            title="Flattrade connected",
            body="The daily Flattrade login is connected.",
            throttle_seconds=0,
        )
    link = connections_link(settings.public_app_url)
    return AlertEvent(
        kind="FLATTRADE_LOGIN_NEEDED",
        subject="flattrade",
        title="Flattrade login needed for today",
        body=f"Log in on the Connections page: {link}"
        if link
        else ("Open the Connections screen and log in."),
        throttle_seconds=0,
    )


def load_sent(session: Session, day: date) -> set[str]:
    rows = session.scalars(select(LoginReminderSend.slot).where(LoginReminderSend.day == day))
    return set(rows)


def record_sent(session: Session, day: date, slot: str, at: datetime) -> bool:
    """Store one send. False when that day and slot is already stored (another process won)."""
    session.add(LoginReminderSend(day=day, slot=slot, sent_at_utc=at))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return False
    return True


def tick(
    session_factory: Callable[[], Session],
    settings: Settings,
    *,
    now: datetime,
    connected: bool,
    alerts: _Alerts,
    trading_day: Callable[[date], bool] = is_trading_day,
) -> tuple[str, ...]:
    """One pass: read what is stored, decide, store, then queue the messages. Returns the slots."""
    local_day = to_ist(now).date()
    if not trading_day(local_day):
        return ()
    with session_factory() as session:
        _, todo = decide(
            now,
            trading_day=trading_day,
            connected=connected,
            already_sent=load_sent(session, local_day),
            slots=reminder_slots(settings),
        )
        done: list[str] = []
        for slot in todo:
            if record_sent(session, local_day, slot, now):
                alerts.submit(build_event(slot, settings))
                done.append(slot)
    return tuple(done)


def _session_connected() -> bool:
    try:
        from app.live.runtime import get_runtime

        return bool(get_runtime().sessions.status().get("connected"))
    except Exception:
        return False


def _default_session_factory() -> Session:
    from app.db import base as db_base

    return db_base.SessionLocal()  # type: ignore[no-any-return]


async def run_login_reminder(
    stop: asyncio.Event,
    settings: Settings,
    *,
    session_factory: Callable[[], Session] | None = None,
    alerts: _Alerts | None = None,
    clock: Callable[[], datetime] = now_utc,
    connected: Callable[[], bool] = _session_connected,
    trading_day: Callable[[date], bool] = is_trading_day,
    poll_seconds: float = POLL_SECONDS,
) -> None:
    if not settings.login_reminder_enabled:
        return
    factory = session_factory or _default_session_factory
    while not stop.is_set():
        try:
            tick(
                factory,
                settings,
                now=clock(),
                connected=connected(),
                alerts=alerts or get_alerts(),
                trading_day=trading_day,
            )
        except Exception:
            logger.exception("login reminder pass failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
        except TimeoutError:
            pass
