from app.live.quote_subscriptions import QuoteSubscriptionManager


class FakeFeed:
    def __init__(self):
        self.subscribed = []
        self.unsubscribed = []

    def subscribe(self, keys):
        self.subscribed.extend(keys)

    def unsubscribe(self, keys):
        self.unsubscribed.extend(keys)


def test_subscription_manager_reference_counts_and_drops_lru():
    feed = FakeFeed()
    manager = QuoteSubscriptionManager(2, feed)
    manager.acquire("NSE", "26000")
    manager.acquire("NSE", "26000")
    manager.acquire("NSE", "26009")
    dropped = manager.acquire("BSE", "1")
    assert dropped == [("NSE", "26009")]
    assert manager.drop_notice("NSE", "26009")
    assert ("NSE", "26000") in manager.subscribed()
