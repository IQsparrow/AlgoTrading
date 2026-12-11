"""Shared live quote subscriptions with named holders (I-2, I-2F item 5).

Every screen that wants streamed quotes asks this one manager, so there is one count against the
feed cap. A key is held by named holders (a screen, a request); holding twice is one hold and
releasing twice is one release. A key nobody holds stays subscribed (it is idle) until its slot is
needed, so a polling screen does not resubscribe each time. At the cap, only the least recently
used idle key is dropped; when every key is held the new one is refused with a ValidationError.
A key another holder still holds is never dropped, and the key just acquired is never dropped.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable

from app.core.errors import ValidationError

Key = tuple[str, str]  # (broker exchange code, broker instrument token)


class QuoteSubscriptionManager:
    def __init__(self, cap: int, feed: object) -> None:
        self.cap = max(1, int(cap))
        self.feed = feed
        self._lock = threading.Lock()
        self._holders: dict[Key, set[str]] = {}
        self._lru: OrderedDict[Key, None] = OrderedDict()  # every subscribed key, oldest first
        self._dropped: dict[Key, bool] = {}

    @staticmethod
    def _key(exchange: str, token: str) -> Key:
        return (exchange.upper(), token)

    def _feed_call(self, name: str, keys: list[Key]) -> None:
        method = getattr(self.feed, name, None)
        if callable(method) and keys:
            method(keys)

    def _acquire_locked(self, key: Key, holder: str) -> list[Key]:
        if key in self._lru:
            self._holders.setdefault(key, set()).add(holder)
            self._lru.move_to_end(key)
            self._dropped.pop(key, None)
            return []
        dropped: list[Key] = []
        if len(self._lru) >= self.cap:
            idle = [k for k in self._lru if not self._holders.get(k)]
            needed = len(self._lru) - self.cap + 1
            if len(idle) < needed:
                raise ValidationError(
                    f"live quote subscriptions are full: all {self.cap} are in use by open "
                    "screens; close one and retry",
                    details={"cap": self.cap, "exchange": key[0], "token": key[1]},
                )
            for old in idle[:needed]:
                self._lru.pop(old, None)
                self._holders.pop(old, None)
                self._dropped[old] = True
                dropped.append(old)
            self._feed_call("unsubscribe", dropped)
        self._lru[key] = None
        self._holders[key] = {holder}
        self._dropped.pop(key, None)
        self._feed_call("subscribe", [key])
        return dropped

    def _release_locked(self, key: Key, holder: str) -> None:
        holders = self._holders.get(key)
        if holders is not None:
            holders.discard(holder)

    def acquire(self, exchange: str, token: str, holder: str) -> list[Key]:
        """Hold one key for `holder`. Returns the idle keys dropped to make room; raises a
        ValidationError when the cap is reached and every key is held."""
        with self._lock:
            return self._acquire_locked(self._key(exchange, token), holder)

    def release(self, exchange: str, token: str, holder: str) -> None:
        """Stop holding one key. Idempotent; the key stays subscribed until its slot is needed."""
        with self._lock:
            self._release_locked(self._key(exchange, token), holder)

    def hold(self, holder: str, keys: Iterable[Key]) -> tuple[list[Key], list[Key]]:
        """Make `holder` hold exactly `keys` (in priority order): keys it no longer wants are
        released first, then each wanted key is acquired. Returns (held, refused)."""
        wanted = list(dict.fromkeys(self._key(ex, tok) for ex, tok in keys))
        held: list[Key] = []
        refused: list[Key] = []
        with self._lock:
            keep = set(wanted)
            for key, holders in self._holders.items():
                if holder in holders and key not in keep:
                    holders.discard(holder)
            for key in wanted:
                try:
                    self._acquire_locked(key, holder)
                except ValidationError:
                    refused.append(key)
                else:
                    held.append(key)
        return held, refused

    def drop_notice(self, exchange: str, token: str) -> bool:
        with self._lock:
            return self._dropped.pop(self._key(exchange, token), False)

    def subscribed(self) -> list[Key]:
        with self._lock:
            return list(self._lru.keys())

    def holders(self, exchange: str, token: str) -> set[str]:
        with self._lock:
            return set(self._holders.get(self._key(exchange, token), set()))


_manager: QuoteSubscriptionManager | None = None
_manager_lock = threading.Lock()


def get_quote_subscription_manager(cap: int, feed: object) -> QuoteSubscriptionManager:
    """The one manager for the running feed. A new feed (runtime rebuilt) starts a new count."""
    global _manager
    with _manager_lock:
        if _manager is None or _manager.feed is not feed or _manager.cap != max(1, int(cap)):
            _manager = QuoteSubscriptionManager(cap, feed)
        return _manager
