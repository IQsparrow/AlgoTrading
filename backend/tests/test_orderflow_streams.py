"""What the live footprint and the live ladder send (OF-501, OF-503)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.orderflow.adapters.mock import MOCK_INSTRUMENT, MockAdapter
from app.orderflow.collector import Collector
from app.orderflow.flow import MINUTE
from app.orderflow.stream import DomRequest, DomStream, FootprintRequest, FootprintStream
from app.orderflow.types import DepthSnapshot, DepthUpdate, TradePrint

GOLD = MOCK_INSTRUMENT.instrument_id
NOW = 1_000 * MINUTE + 30_000


class Feed:
    """A collector with a clock set by hand and a proven book at 100/101."""

    def __init__(self) -> None:
        self.now = NOW
        self.made = Collector(MockAdapter(now_ms=lambda: self.now), clock=lambda: self.now)
        self.made.instrument = MOCK_INSTRUMENT
        self.made._connected = True
        self.made.builder.on_update(DepthUpdate(1, 10, 0, (), (), NOW, NOW))
        bids = tuple((p, 5) for p in range(100, 50, -1))
        asks = tuple((p, 7) for p in range(101, 151))
        self.made.builder.on_snapshot(DepthSnapshot(10, bids, asks, NOW, NOW))
        self.number = 0

    def trade(self, side: str, qty: int, price: int = 100, at: int | None = None) -> None:
        self.number += 1
        when = self.now if at is None else at
        one = TradePrint(self.number, price, qty, qty, side, when, when, "mock")  # type: ignore[arg-type]
        if self.made.flow.add(one):
            self.made.footprint.add(one)

    def book(self, bids: tuple = (), asks: tuple = ()) -> None:
        last = self.made.builder._last_id or 10
        self.made.builder.on_update(DepthUpdate(last + 1, last + 1, last, bids, asks, NOW, NOW))


@pytest.fixture
def feed() -> Feed:
    return Feed()


def footprint(feed: Feed, **options) -> FootprintStream:
    return FootprintStream(FootprintRequest(GOLD, row=1, **options), lambda: feed.made)


def test_the_footprint_sends_every_bar_once_and_then_the_changed_one(feed):
    feed.trade("BUY", 2, 100, NOW - 2 * MINUTE)
    feed.trade("SELL", 1, 100, NOW - 2 * MINUTE)
    feed.trade("BUY", 3, 101)
    stream = footprint(feed)
    sent = stream.next()
    assert sent and (sent["channel"], sent["type"], sent["simulated"]) == (
        "footprint",
        "snapshot",
        True,
    )
    assert (sent["data"]["first"], sent["data"]["last"]) == (True, True)
    bars = sent["data"]["bars"]
    assert [b["t"] // MINUTE for b in bars] == [998, 999, 1000]
    assert bars[0]["rows"] == [[100, 2, 1, 0]] and bars[1]["rows"] == []
    assert (bars[0]["buy"], bars[0]["sell"], bars[0]["poc"], bars[0]["trades"]) == (2, 1, 100, 2)
    assert [b["complete"] for b in bars] == [False, True, True]
    assert [b["forming"] for b in bars] == [False, False, True]
    assert stream.next() is None

    feed.trade("SELL", 6, 100)
    update = stream.next()
    assert update and update["type"] == "update"
    assert [b["t"] // MINUTE for b in update["data"]["bars"]] == [1000]
    # 6 sold at 100 against 3 bought one row higher is under three times; inside the row it is all.
    assert update["data"]["bars"][0]["rows"] == [[100, 0, 6, 8], [101, 3, 0, 4]]


def test_the_end_of_a_bar_and_a_loss_send_the_bars_they_touch(feed):
    feed.trade("BUY", 1, 100, NOW - 3 * MINUTE)
    stream = footprint(feed)
    stream.next()
    feed.now += MINUTE
    ended = stream.next()
    assert ended
    assert [(b["t"] // MINUTE, b["forming"]) for b in ended["data"]["bars"]] == [
        (1000, False),
        (1001, True),
    ]
    feed.number += 4  # four trades never arrive
    feed.trade("BUY", 1)
    lost = stream.next()
    assert lost
    assert [(b["t"] // MINUTE, b["complete"]) for b in lost["data"]["bars"]] == [
        (998, False),
        (999, False),
        (1000, False),
        (1001, False),
    ]


def test_a_large_footprint_comes_in_parts(feed, monkeypatch):
    monkeypatch.setattr("app.orderflow.stream.PART_ROWS", 3)
    for back in range(5, 0, -1):
        for price in (100, 101):
            feed.trade("BUY", 1, price, NOW - back * MINUTE)
    stream = footprint(feed, bars=4)
    parts = [stream.next(), stream.next(), stream.next()]
    assert [p["data"]["last"] for p in parts if p] == [False, True] and parts[2] is None
    times = [b["t"] // MINUTE for p in parts[:2] if p for b in p["data"]["bars"]]
    assert times == [997, 998, 999, 1000]


def test_the_smallest_imbalance_is_given_in_the_contracts_unit(feed):
    feed.trade("BUY", 9)
    small = footprint(feed, min_qty=Decimal("0.0085")).next()
    large = footprint(feed, min_qty=Decimal("0.0095")).next()
    assert small and small["data"]["bars"][0]["rows"] == [[100, 9, 0, 4]]
    assert large and large["data"]["bars"][0]["rows"] == [[100, 9, 0, 0]]


def ladder(feed: Feed, **options) -> DomStream:
    return DomStream(DomRequest(GOLD, **options), lambda: feed.made)


def test_the_ladder_is_sent_whole_and_only_when_it_changed(feed):
    feed.trade("BUY", 4, 101)
    feed.trade("SELL", 9, 100, NOW - 20 * MINUTE)  # before the window
    stream = ladder(feed, half=2, minutes=5)
    sent = stream.next()
    assert sent and sent["type"] == "snapshot" and sent["best"] == [100, 101]
    data = sent["data"]
    assert data["rows"] == [
        [102, 0, 7, 0, 0],
        [101, 0, 7, 4, 0],
        [100, 5, 0, 0, 0],
        [99, 5, 0, 0, 0],
        [98, 5, 0, 0, 0],
    ]
    assert data["imbalance"] == [[5, "-0.17"], [10, "-0.17"], [20, "-0.17"]]
    assert data["traded_since"] == 996 * MINUTE and data["traded_complete"] is True
    assert stream.next() is None
    feed.book(bids=((100, 50),))
    update = stream.next()
    assert update and update["type"] == "update" and update["data"]["rows"][2] == [100, 50, 0, 0, 0]


def test_the_rows_stay_until_the_price_has_moved_half_way(feed):
    stream = ladder(feed, half=6)
    top = lambda: stream.next()["data"]["rows"][0][0]  # noqa: E731
    assert top() == 106
    feed.book(asks=tuple((p, 0) for p in (101, 102, 103)), bids=((103, 1),))
    assert top() == 106  # middle 103
    feed.book(asks=tuple((p, 0) for p in (104, 105)), bids=((104, 1),))
    assert top() == 111  # middle 105


def test_without_a_proven_book_the_ladder_has_no_quantities(feed):
    stream = ladder(feed)
    stream.next()
    feed.made.builder.reset("an event is missing from the stream")
    sent = stream.next()
    assert sent and sent["best"] is None and sent["data"]["rows"] is None
    assert sent["data"]["imbalance"] == [] and sent["reason"]
    assert stream.next() is None


def test_another_contract_gets_nothing(feed):
    stream = DomStream(DomRequest("binance_usdm:XAUUSDT"), lambda: feed.made)
    sent = stream.next()
    assert sent and (sent["status"], sent["data"]) == ("STOPPED", {})
