"""One shared count of live quote subscriptions (I-2F item 5)."""

import threading

import pytest

from app.core.errors import ValidationError
from app.live.quote_subscriptions import QuoteSubscriptionManager


class FakeFeed:
    def __init__(self):
        self.subscribed = []
        self.unsubscribed = []
        self.events = []

    def subscribe(self, keys):
        self.subscribed.extend(keys)
        self.events.extend(("+", key) for key in keys)

    def unsubscribe(self, keys):
        self.unsubscribed.extend(keys)
        self.events.extend(("-", key) for key in keys)


def test_item5_only_an_idle_key_is_dropped_at_the_cap():
    # Rewritten (I-2F): the old test expected a key still held by a screen to be evicted.
    feed = FakeFeed()
    manager = QuoteSubscriptionManager(2, feed)
    manager.acquire("NSE", "26000", "watchlist")
    manager.acquire("NSE", "26009", "chain")
    manager.release("NSE", "26009", "chain")  # idle now, still streamed
    dropped = manager.acquire("BSE", "1", "watchlist")
    assert dropped == [("NSE", "26009")]
    assert feed.unsubscribed == [("NSE", "26009")]
    assert manager.drop_notice("NSE", "26009")
    assert set(manager.subscribed()) == {("NSE", "26000"), ("BSE", "1")}


def test_item5_a_key_two_holders_share_survives_one_release():
    feed = FakeFeed()
    manager = QuoteSubscriptionManager(2, feed)
    manager.acquire("NSE", "26000", "watchlist")
    manager.acquire("NSE", "26000", "chain")
    manager.acquire("NSE", "26009", "chain")
    manager.release("NSE", "26000", "chain")
    assert manager.holders("NSE", "26000") == {"watchlist"}
    # The cap is reached; 26000 is still held by the watchlist and 26009 by the chain.
    with pytest.raises(ValidationError):
        manager.acquire("BSE", "1", "other")
    assert ("NSE", "26000") in manager.subscribed()
    assert feed.unsubscribed == []


def test_item5_at_the_cap_with_every_key_held_the_new_one_is_refused():
    feed = FakeFeed()
    manager = QuoteSubscriptionManager(2, feed)
    manager.acquire("NSE", "1", "a")
    manager.acquire("NSE", "2", "b")
    with pytest.raises(ValidationError) as exc:
        manager.acquire("NSE", "3", "c")
    assert "full" in exc.value.message and exc.value.details["cap"] == 2
    assert manager.subscribed() == [("NSE", "1"), ("NSE", "2")]
    assert feed.unsubscribed == [] and ("NSE", "3") not in feed.subscribed


def test_item5_release_is_idempotent_and_holding_twice_is_one_hold():
    manager = QuoteSubscriptionManager(1, FakeFeed())
    manager.acquire("NSE", "1", "a")
    manager.acquire("NSE", "1", "a")
    manager.release("NSE", "1", "a")
    manager.release("NSE", "1", "a")  # second release does nothing
    manager.release("NSE", "999", "a")  # a key never held does nothing
    assert manager.holders("NSE", "1") == set()
    assert manager.acquire("NSE", "2", "b") == [("NSE", "1")]  # idle, so it gave its slot


def test_item5_the_key_just_acquired_is_never_dropped():
    manager = QuoteSubscriptionManager(1, FakeFeed())
    manager.acquire("NSE", "1", "a")
    manager.release("NSE", "1", "a")
    manager.acquire("NSE", "2", "b")
    assert manager.subscribed() == [("NSE", "2")]
    assert manager.holders("NSE", "2") == {"b"}


def test_item5_hold_replaces_a_holders_set_and_reports_refusals():
    manager = QuoteSubscriptionManager(3, FakeFeed())
    manager.acquire("NSE", "9", "watchlist")
    held, refused = manager.hold("chain", [("NSE", "1"), ("NSE", "2"), ("NSE", "3")])
    assert held == [("NSE", "1"), ("NSE", "2")] and refused == [("NSE", "3")]
    held, refused = manager.hold("chain", [("NSE", "4")])  # 1 and 2 become idle and give room
    assert held == [("NSE", "4")] and refused == []
    assert manager.holders("NSE", "9") == {"watchlist"}


def test_item5_threads_acquiring_and_releasing_keep_one_consistent_count():
    feed = FakeFeed()
    cap = 8
    manager = QuoteSubscriptionManager(cap, feed)
    errors: list[BaseException] = []
    refused = [0]
    lock = threading.Lock()

    def worker(n: int) -> None:
        try:
            for i in range(200):
                token = str((n * 7 + i) % 12)
                try:
                    manager.acquire("NSE", token, f"t{n}")
                except ValidationError:
                    with lock:
                        refused[0] += 1
                    continue
                assert len(manager.subscribed()) <= cap
                manager.release("NSE", token, f"t{n}")
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(manager.subscribed()) <= cap
    assert all(manager.holders(ex, tok) == set() for ex, tok in manager.subscribed())
    # Replaying the feed calls in order gives exactly the manager's set: no double subscribe, no
    # drop of a key that was not subscribed.
    net: set[tuple[str, str]] = set()
    for sign, key in feed.events:
        if sign == "+":
            assert key not in net
            net.add(key)
        else:
            assert key in net
            net.remove(key)
    assert net == set(manager.subscribed())
