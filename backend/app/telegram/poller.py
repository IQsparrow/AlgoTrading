"""The Telegram poller (D107), modelled on the live runner: one process holds a Postgres
advisory lock and reads every saved connection in turn. Off unless TELEGRAM_READER_ENABLED.

It reads what is new now. A message older than the age limit is logged and dropped, so nothing
that piled up while the reader was down turns into signals later.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.time import as_utc, now_utc
from app.db import base as db_base
from app.db.models import TelegramConnection
from app.telegram import registry, service
from app.telegram.contract import TelegramReader

LOCK_KEY = 811_002_027  # Postgres advisory lock for the single Telegram poller
logger = logging.getLogger(__name__)


class TelegramPoller:
    def __init__(
        self,
        *,
        session_factory: Callable[[], Session],
        settings: Settings,
        reader_for: Callable[[str], TelegramReader] = registry.get,
        clock: Callable[[], datetime] = now_utc,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._reader_for = reader_for
        self._clock = clock
        self._lock_conn: Connection | None = None
        self.owns_lock = False
        self.running = False
        self.last_run_at: datetime | None = None
        self.last_error = ""
        self.last_summary: dict[str, Any] = {}

    def ensure_lock(self, engine: Engine) -> bool:
        """Take the single-poller lock. SQLite (tests) has one process, so it always holds."""
        if self.owns_lock:
            return True
        if engine.dialect.name != "postgresql":
            self.owns_lock = True
            return True
        conn = engine.connect()
        got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar())
        if got:
            self._lock_conn = conn
            self.owns_lock = True
        else:
            conn.close()
        return got

    def release_lock(self) -> None:
        if self._lock_conn is not None:
            self._lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            self._lock_conn.close()
        self._lock_conn = None
        self.owns_lock = False

    def run_once(self, now: datetime) -> dict[str, Any]:
        now = as_utc(now)
        self.last_run_at = now
        max_age = timedelta(seconds=self._settings.telegram_max_message_age_seconds)
        db = self._session_factory()
        try:
            if not self.ensure_lock(cast(Engine, db.get_bind())):
                return {"skipped": "another process holds the Telegram poller lock"}
            summary: dict[str, Any] = {}
            ids = list(db.scalars(select(TelegramConnection.id).order_by(TelegramConnection.id)))
            for connection_id in ids:
                connection = db.get(TelegramConnection, connection_id)
                if connection is None:
                    continue
                try:
                    reader = self._reader_for(connection.reader_id)
                    summary[connection_id] = service.poll_connection(
                        db, connection, reader, now, max_age
                    )
                except Exception as exc:  # one connection never stops the others
                    db.rollback()
                    self.last_error = type(exc).__name__
                    logger.error("telegram poll failed (%s)", type(exc).__name__)
                    summary[connection_id] = {"error": type(exc).__name__}
            self.last_summary = summary
            return summary
        finally:
            db.close()

    async def run_forever(self, stop: asyncio.Event, interval: float = 5.0) -> None:
        self.running = True
        try:
            while not stop.is_set():
                try:
                    await asyncio.to_thread(self.run_once, self._clock())
                except Exception as exc:  # the loop keeps running; the error is in status
                    self.last_error = type(exc).__name__
                    logger.error("telegram poller loop failed (%s)", type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=max(interval, 1.0))
                except TimeoutError:
                    continue
        finally:
            self.running = False

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "owns_lock": self.owns_lock,
            "last_run_at": None if self.last_run_at is None else self.last_run_at.isoformat(),
            "last_error": self.last_error,
        }


_poller: TelegramPoller | None = None


def _session() -> Session:
    session: Session = db_base.SessionLocal()
    return session


def get_poller() -> TelegramPoller:
    """The process-wide poller. Created on first use; it runs only when the app starts it."""
    global _poller
    if _poller is None:
        _poller = TelegramPoller(session_factory=_session, settings=get_settings())
    return _poller


def current_status() -> dict[str, Any]:
    """Status without creating a poller: all off when it was never started."""
    if _poller is None:
        return {"running": False, "owns_lock": False, "last_run_at": None, "last_error": ""}
    return _poller.status()
