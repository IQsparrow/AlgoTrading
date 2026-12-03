"""Small in-memory limits for the bridge's calls (docs/29 section 12.4). Per process: they slow a
runaway or guessing client down; they are not a security boundary on their own."""

from __future__ import annotations

import threading
import time
from collections import deque

_LOCK = threading.Lock()
_HITS: dict[str, deque[float]] = {}
_MAX_KEYS = 5000


def hit(key: str, limit: int, window_seconds: float, now: float | None = None) -> bool:
    """Count one event for `key`. True while at most `limit` events fell in the last
    `window_seconds` (this one included), False once it is over the limit."""
    moment = time.monotonic() if now is None else now
    with _LOCK:
        if len(_HITS) > _MAX_KEYS:
            _HITS.clear()
        events = _HITS.setdefault(key, deque())
        while events and moment - events[0] > window_seconds:
            events.popleft()
        events.append(moment)
        return len(events) <= limit


def reset() -> None:
    with _LOCK:
        _HITS.clear()
