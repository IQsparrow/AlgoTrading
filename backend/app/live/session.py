"""In-memory Flattrade session (D81). The token is never logged or returned by an API."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.time import now_utc
from app.live.clock import token_expiry


@dataclass(frozen=True)
class FlattradeSession:
    token: str = field(repr=False)
    client: str = field(repr=False)  # the client code is sent in requests, never shown in status
    issued_utc: datetime
    expires_utc: datetime

    def expired(self, now: datetime) -> bool:
        return now >= self.expires_utc


class SessionStore:
    """One session per process. A restart clears it, so a new login is needed (D81)."""

    def __init__(self, clock: Callable[[], datetime] = now_utc) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._session: FlattradeSession | None = None

    def store(self, *, token: str, client: str) -> FlattradeSession:
        if not token:
            raise ValueError("an empty token cannot be stored")
        issued = self._clock()
        session = FlattradeSession(
            token=token, client=client, issued_utc=issued, expires_utc=token_expiry(issued)
        )
        with self._lock:
            self._session = session
        return session

    def current(self) -> FlattradeSession | None:
        with self._lock:
            session = self._session
            if session is not None and session.expired(self._clock()):
                self._session = None
                return None
            return session

    def clear(self) -> None:
        with self._lock:
            self._session = None

    def status(self) -> dict[str, Any]:
        session = self.current()
        if session is None:
            return {"connected": False, "issued_at": None, "expires_at": None}
        return {
            "connected": True,
            "issued_at": session.issued_utc.isoformat(),
            "expires_at": session.expires_utc.isoformat(),
        }
