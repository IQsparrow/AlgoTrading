"""Order-book subscriptions (C-4, D133; spec docs/16 section 9).

The broker streams five levels per side. Only a few books stream at once: the ones looked at most
recently. An older one is stopped when its slot is needed; its quotes keep streaming.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime

Key = tuple[str, str]  # (broker exchange code, broker instrument token)
PULL_EVERY_SECONDS = 5  # at most one REST quote per book in this time


class DepthSubscriptions:
    def __init__(self, cap: int, feed: object) -> None:
        self.cap = max(1, int(cap))
        self.feed = feed
        self._lock = threading.Lock()
        self._keys: OrderedDict[Key, None] = OrderedDict()  # oldest view first
        self._pulled: dict[Key, datetime] = {}

    def view(self, exchange: str, token: str) -> list[Key]:
        """Stream this book. Returns the books stopped to make room."""
        key = (exchange.upper(), token)
        dropped: list[Key] = []
        with self._lock:
            self._keys[key] = None
            self._keys.move_to_end(key)
            while len(self._keys) > self.cap:
                old, _ = self._keys.popitem(last=False)
                self._pulled.pop(old, None)
                dropped.append(old)
        stop = getattr(self.feed, "unsubscribe_depth", None)
        if dropped and callable(stop):
            stop(dropped)
        start = getattr(self.feed, "subscribe", None)
        if callable(start):
            start([key], depth=True)  # a no-op in the feed when it already streams
        return dropped

    def may_pull(self, exchange: str, token: str, now: datetime) -> bool:
        """True at most once per PULL_EVERY_SECONDS for one book: the REST quote is a fallback."""
        key = (exchange.upper(), token)
        with self._lock:
            last = self._pulled.get(key)
            if last is not None and (now - last).total_seconds() < PULL_EVERY_SECONDS:
                return False
            self._pulled[key] = now
            return True

    def viewed(self) -> list[Key]:
        with self._lock:
            return list(self._keys)


_subscriptions: DepthSubscriptions | None = None
_subscriptions_lock = threading.Lock()


def get_depth_subscriptions(cap: int, feed: object) -> DepthSubscriptions:
    """The one set for the running feed. A new feed (runtime rebuilt) starts a new set."""
    global _subscriptions
    with _subscriptions_lock:
        current = _subscriptions
        if current is None or current.feed is not feed or current.cap != max(1, int(cap)):
            current = _subscriptions = DepthSubscriptions(cap, feed)
        return current
