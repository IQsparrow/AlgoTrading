"""The price ladder and the book's imbalance with known answers (OF-503)."""

from __future__ import annotations

import random
from decimal import Decimal

from app.orderflow.book import BookBuilder
from app.orderflow.dom import imbalance, ladder, middle_row
from app.orderflow.types import DepthSnapshot, DepthUpdate


def book(bids: dict[int, int], asks: dict[int, int], *, complete: bool = False) -> BookBuilder:
    builder = BookBuilder()
    builder.on_update(DepthUpdate(1, 10, 0, (), (), 0, 0))
    snapshot = DepthSnapshot(10, tuple(bids.items()), tuple(asks.items()), 0, 0, complete, complete)
    assert builder.on_snapshot(snapshot)
    return builder


def test_the_ladder_is_the_book_highest_price_first():
    made = ladder(book({100: 5, 98: 2}, {101: 7, 103: 1}), {101: (4, 0), 100: (0, 3)}, 100, 3, 1)
    assert [(r.row, r.bid, r.ask, r.buy, r.sell) for r in made] == [
        (103, 0, 1, 0, 0),
        (102, 0, 0, 0, 0),
        (101, 0, 7, 4, 0),
        (100, 5, 0, 0, 3),
        (99, 0, 0, 0, 0),
        (98, 2, 0, 0, 0),
        (97, None, 0, 0, 0),  # below what the snapshot covered: unknown, not empty
    ]


def test_a_complete_book_has_no_unknown_rows():
    made = ladder(book({100: 5}, {101: 7}, complete=True), {}, 100, 2, 1)
    assert all(r.bid is not None and r.ask is not None for r in made)


def test_grouped_rows_add_up_and_half_known_rows_are_unknown():
    # Rows of 5: 95-99, 100-104, 105-109. The bids are known from 97, the asks up to 106.
    made = ladder(book({100: 5, 99: 1, 97: 2}, {102: 7, 104: 1, 106: 9}), {}, 20, 1, 5)
    assert [(r.row, r.bid, r.ask) for r in made] == [(21, 0, None), (20, 5, 8), (19, None, 0)]


def test_orders_seen_outside_the_proven_range_stay_unknown():
    builder = book({100: 5, 98: 1}, {101: 7, 103: 1})
    builder.on_update(DepthUpdate(11, 12, 10, ((96, 9),), ((105, 9),), 1, 1))
    made = {r.row: r for r in ladder(builder, {}, 100, 5, 1)}
    assert made[96].bid is None and made[105].ask is None


def test_the_ladder_equals_the_book_after_random_changes():
    rng = random.Random(3)
    builder = book({p: 5 for p in range(900, 1000)}, {p: 5 for p in range(1000, 1100)})
    for number in range(10, 400):
        price = rng.randrange(900, 999)
        ask = rng.randrange(1001, 1100)
        change = DepthUpdate(
            number + 1, number + 1, number, ((price, rng.randrange(9)),), ((ask, 3),), 1, 1
        )
        builder.on_update(change)
        assert builder.synced
        made = ladder(builder, {}, 1000, 99, 1)
        assert {r.row: r.bid for r in made if r.bid} == {
            p: q for p, q in builder.book.bids.items() if p >= 901
        }
        assert {r.row: r.ask for r in made if r.ask} == builder.book.asks


def test_imbalance_of_the_book():
    assert imbalance(book({100: 30}, {101: 10}), 1) == Decimal("0.50")
    assert imbalance(book({100: 10}, {101: 30}), 1) == Decimal("-0.50")
    deep = book({100: 10, 99: 20, 98: 900}, {101: 10, 102: 0, 103: 5, 104: 900})
    assert imbalance(deep, 2) == Decimal("0.33")  # (30 - 15) / 45, empty prices are no level


def test_no_imbalance_where_the_book_is_not_proven():
    assert imbalance(BookBuilder(), 5) is None
    assert imbalance(book({100: 30}, {101: 10}), 5) is None  # five levels are not known
    assert imbalance(book({100: 30}, {101: 10}, complete=True), 5) == Decimal("0.50")
    assert imbalance(book({}, {}, complete=True), 5) is None
    builder = book({100: 5, 99: 1}, {101: 7, 102: 1})
    builder.on_update(DepthUpdate(11, 12, 10, ((99, 0), (95, 4)), (), 1, 1))
    assert imbalance(builder, 2) is None  # the second bid lies outside the proven range


def test_middle_row():
    assert middle_row(book({104: 1}, {106: 1}), 5) == 21
    assert middle_row(BookBuilder(), 1) is None
    assert middle_row(book({}, {5: 1}, complete=True), 1) is None
