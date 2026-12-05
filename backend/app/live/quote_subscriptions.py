"""Shared reference-counted live quote subscriptions (I-2).

Every screen asks this manager for an exchange/token. It touches LRU usage, respects the
configured feed cap, and unsubscribes the least-recently-viewed key when an overflow arrives.
"""

from __future__ import annotations

import threading
from collections import OrderedDict


class QuoteSubscriptionManager:
    def __init__(self, cap: int, feed: object) -> None:
        self.cap = max(1, int(cap))
        self.feed = feed
        self._lock = threading.Lock()
        self._refs: dict[tuple[str, str], int] = {}
        self._lru: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._dropped: OrderedDict[tuple[str, str], bool] = OrderedDict()

    def acquire(self, exchange: str, token: str) -> list[tuple[str, str]]:
        key = (exchange.upper(), token)
        with self._lock:
            self._refs[key] = self._refs.get(key, 0) + 1
            self._lru[key] = None
            self._lru.move_to_end(key)
            dropped: list[tuple[str, str]] = []
            while len(self._refs) > self.cap:
                old, _ = self._lru.popitem(last=False)
                if self._refs.get(old, 0) <= 1:
                    self._refs.pop(old, None)
                    self._dropped[old] = True
                    dropped.append(old)
                    unsubscribe = getattr(self.feed, "unsubscribe", None)
                    if callable(unsubscribe):
                        unsubscribe([old])
                else:
                    self._refs[old] = self._refs[old] - 1
                    self._lru[old] = None
            subscribe = getattr(self.feed, "subscribe", None)
            if callable(subscribe):
                subscribe([key])
            return dropped

    def release(self, exchange: str, token: str) -> None:
        key = (exchange.upper(), token)
        with self._lock:
            count = self._refs.get(key, 0)
            if count <= 1:
                self._refs.pop(key, None)
                self._lru.pop(key, None)
                unsubscribe = getattr(self.feed, "unsubscribe", None)
                if callable(unsubscribe):
                    unsubscribe([key])
            else:
                self._refs[key] = count - 1
                self._lru.move_to_end(key)

    def drop_notice(self, exchange: str, token: str) -> bool:
        key = (exchange.upper(), token)
        with self._lock:
            return self._dropped.pop(key, False)

    def subscribed(self) -> list[tuple[str, str]]:
        with self._lock:
            return list(self._lru.keys())


_manager: QuoteSubscriptionManager | None = None
_manager_lock = threading.Lock()


def get_quote_subscription_manager(cap: int, feed: object) -> QuoteSubscriptionManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = QuoteSubscriptionManager(cap, feed)
        elif _manager.feed is not feed or _manager.cap != cap:
            _manager = QuoteSubscriptionManager(cap, feed)
        return _manager
