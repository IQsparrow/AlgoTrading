"""The order book at any depth, kept as pictures or as changes, and its figures."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.india_orderflow.book import MAX_SKEW_MS, Book
from app.india_orderflow.events import BookLevel, BookPicture, Quality
from app.india_orderflow.providers.base import BookMode
from tests.india_feed_kit import NIFTY_FUT, T0, change, picture

BEST = Quality.PROVIDER_AGGREGATED


def raw(bids: list[tuple[int, int]], asks: list[tuple[int, int]], count: int = 5) -> BookPicture:
    return BookPicture(
        "SIM",
        NIFTY_FUT.id,
        T0,
        tuple(BookLevel(price, qty) for price, qty in bids),
        tuple(BookLevel(price, qty) for price, qty in asks),
        levels_sent=count,
    )


def test_the_figures_of_a_five_level_book_are_known_answers():
    book = Book(BookMode.PICTURE, 5)
    assert not book.usable and book.quality(BEST) is Quality.UNKNOWN
    assert book.picture(
        raw(
            [(1000, 300), (999, 100), (998, 100), (997, 50), (996, 50)],
            [(1002, 100), (1003, 100), (1004, 100), (1005, 50), (1006, 50)],
        )
    )
    figures = book.figures()
    assert figures is not None
    assert (figures.best_bid, figures.best_ask, figures.spread) == (1000, 1002, 2)
    assert figures.mid == Decimal(1001)
    assert (figures.bid_qty, figures.ask_qty) == (600, 400)
    assert figures.ratio == Decimal("1.5")
    assert figures.imbalance == Decimal("0.2")  # (600 - 400) / 1000
    # Best prices weighted by the other side's best quantity: more bids pull it to the ask.
    assert figures.microprice == Decimal("1001.5")  # (1000 * 100 + 1002 * 300) / 400
    assert figures.weighted_mid == Decimal("1001.2")  # (1000 * 400 + 1002 * 600) / 1000
    assert book.known_range() == (996, 1006)
    assert book.quality(BEST) is BEST
    assert [level.price for level in book.bid_levels()] == [1000, 999, 998, 997, 996]
    assert [level.price for level in book.ask_levels()] == [1002, 1003, 1004, 1005, 1006]


@pytest.mark.parametrize("depth", [5, 30, 200])
def test_the_book_holds_as_many_levels_as_the_feed_sends(depth: int):
    book = Book(BookMode.PICTURE, depth)
    assert book.picture(picture(NIFTY_FUT, 5000, 5001, depth))
    figures = book.figures()
    assert figures is not None
    assert len(book.bids) == len(book.asks) == depth
    assert figures.bid_qty == figures.ask_qty == sum(100 + i for i in range(depth))
    assert figures.imbalance == 0
    assert figures.microprice == figures.mid == Decimal("5000.5")
    assert book.known_range() == (5000 - depth + 1, 5001 + depth - 1)
    assert not book.partial


@pytest.mark.parametrize(
    ("bids", "asks", "why"),
    [
        ([(1001, 10)], [(1001, 10)], "not below"),  # locked
        ([(1002, 10)], [(1001, 10)], "not below"),  # crossed
        ([(1000, 10), (1000, 10)], [(1001, 10)], "order of price"),  # a price twice
        ([(999, 10), (1000, 10)], [(1001, 10)], "order of price"),  # worst first
        ([(1000, 10)], [(1002, 10), (1001, 10)], "order of price"),
        ([(1000, 0)], [(1001, 10)], "without a price or a quantity"),
        ([(0, 10)], [(1001, 10)], "without a price or a quantity"),
        ([(1000, -5)], [(1001, 10)], "without a price or a quantity"),
    ],
)
def test_a_book_that_cannot_be_true_is_refused_and_the_old_one_is_not_kept(bids, asks, why):
    book = Book(BookMode.PICTURE, 1)
    assert book.picture(raw([(1000, 10)], [(1001, 10)], 1))
    assert not book.picture(raw(bids, asks, 1))
    assert why in book.fault
    assert not book.usable and book.figures() is None and book.known_range() is None
    assert book.bids == {} and book.asks == {}
    assert book.quality(BEST) is Quality.UNKNOWN
    assert book.picture(raw([(1000, 10)], [(1001, 10)], 1))  # the next good one is taken
    assert book.usable


def test_fewer_levels_than_subscribed_is_partial_and_half_a_book_has_no_figures():
    book = Book(BookMode.PICTURE, 5)
    assert book.picture(raw([(1000, 10), (999, 10), (998, 10)], [(1001, 10)] * 1))
    assert book.usable and book.partial and book.quality(BEST) is Quality.PARTIAL
    assert book.figures() is not None
    assert book.picture(raw([(1000, 10)], []))
    assert book.usable and book.quality(BEST) is Quality.PARTIAL
    assert book.figures() is None and book.known_range() is None


def test_changes_are_applied_in_order_and_a_missing_one_drops_the_book():
    book = Book(BookMode.CHANGES, 3)
    assert not book.change(change(NIFTY_FUT, 11, 10, bids=[(1000, 5)]))  # no first picture
    assert book.quality(Quality.VERIFIED) is Quality.GAP_DETECTED
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 3, sequence=10))
    assert book.change(
        change(NIFTY_FUT, 11, 10, bids=[(1000, 7), (998, 0), (997, 40)], asks=[(1001, 0)])
    )
    assert {price: level.qty for price, level in book.bids.items()} == {1000: 7, 999: 101, 997: 40}
    assert sorted(book.asks) == [1002, 1003]
    assert book.sequence == 11 and book.quality(Quality.VERIFIED) is Quality.PARTIAL
    assert book.change(change(NIFTY_FUT, 12, 11, asks=[(1001, 9)]))
    assert book.quality(Quality.VERIFIED) is Quality.VERIFIED

    assert not book.change(change(NIFTY_FUT, 14, 13, bids=[(1000, 1)]))  # 13 never arrived
    assert "12" in book.fault and book.bids == {}
    assert book.quality(Quality.VERIFIED) is Quality.GAP_DETECTED
    assert not book.change(change(NIFTY_FUT, 15, 14, bids=[(1000, 1)]))  # still no picture
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 3, sequence=20))
    assert book.change(change(NIFTY_FUT, 21, 20, bids=[(1000, 1)]))
    assert book.usable


def test_a_change_that_crosses_the_book_or_has_a_bad_number_drops_it():
    book = Book(BookMode.CHANGES, 2)
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 2, sequence=1))
    assert not book.change(change(NIFTY_FUT, 2, 1, bids=[(1001, 5)]))
    assert "not below" in book.fault and book.quality(Quality.VERIFIED) is Quality.UNKNOWN
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 2, sequence=5))
    assert not book.change(change(NIFTY_FUT, 6, 5, asks=[(1002, -1)]))
    assert "bad price or quantity" in book.fault


def test_bids_and_asks_sent_apart_are_a_book_only_when_of_the_same_moment():
    book = Book(BookMode.PICTURE, 20)
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 20, side="BID", at=T0))
    assert not book.usable and "one side" in book.fault and book.figures() is None
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 20, side="ASK", at=T0 + 200))
    assert book.usable and book.figures() is not None
    # The bids move on, the asks do not follow in time: no figure is read across the two.
    late = T0 + 200 + MAX_SKEW_MS + 1
    assert book.picture(picture(NIFTY_FUT, 999, 1001, 20, side="BID", at=late))
    assert not book.usable and "same moment" in book.fault
    assert book.picture(picture(NIFTY_FUT, 999, 1001, 20, side="ASK", at=late))
    assert book.usable and len(book.asks) == 20


def test_a_broken_connection_drops_the_book_as_a_gap():
    book = Book(BookMode.PICTURE, 5)
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 5))
    book.drop("the feed failed")
    assert (book.usable, book.fault) == (False, "the feed failed")
    assert book.quality(BEST) is Quality.GAP_DETECTED and book.bids == {}
    assert book.picture(picture(NIFTY_FUT, 1000, 1001, 5))
    assert book.quality(BEST) is BEST
