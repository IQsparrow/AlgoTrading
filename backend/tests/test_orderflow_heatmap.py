"""The heatmap's columns with known answers (docs/orderflow/TEST_PLAN.md, OF-402)."""

from __future__ import annotations

import random

import numpy as np

from app.orderflow import heatmap
from app.orderflow.book import BookBuilder
from app.orderflow.heatmap import Heatmap, rows, take
from app.orderflow.types import DepthSnapshot, DepthUpdate


def book(bids: dict[int, int], asks: dict[int, int], *, complete: bool = False) -> BookBuilder:
    builder = BookBuilder()
    builder.on_update(DepthUpdate(1, 10, 0, (), (), 0, 0))
    snapshot = DepthSnapshot(10, tuple(bids.items()), tuple(asks.items()), 0, 0, complete, complete)
    assert builder.on_snapshot(snapshot)
    return builder


def test_a_sample_holds_the_known_range_and_real_zeros():
    sample = take(book({100: 5, 97: 2}, {101: 7, 104: 1}))
    assert sample is not None
    assert (sample.low, sample.cells.tolist()) == (97, [2, 0, 0, 5, 7, 0, 0, 1])
    assert (sample.bid, sample.ask) == (100, 101)


def test_a_complete_side_is_known_to_be_empty_further_out(monkeypatch):
    monkeypatch.setattr(heatmap, "MAX_SIDE_TICKS", 4)
    sample = take(book({100: 5}, {101: 7}, complete=True))
    assert sample is not None
    assert (sample.low, sample.cells.tolist()) == (96, [0, 0, 0, 0, 5, 7, 0, 0, 0, 0])


def test_orders_seen_outside_the_known_range_are_left_out():
    builder = book({100: 5, 98: 1}, {101: 7, 103: 1})
    builder.on_update(DepthUpdate(11, 12, 10, ((90, 9),), ((110, 9),), 1, 1))
    sample = take(builder)
    assert sample is not None and (sample.low, len(sample.cells)) == (98, 6)


def test_no_sample_without_a_proven_two_sided_book():
    assert take(BookBuilder()) is None
    assert take(book({100: 5}, {}, complete=True)) is None


def test_price_rows_add_up_and_leave_out_half_known_rows():
    # Ticks 97 to 104. Rows of 3: 96-98 is half known, 99-101 and 102-104 are whole.
    sample = take(book({100: 5, 97: 2}, {101: 7, 104: 1}))
    assert sample is not None
    found = rows(sample, 3, 100)
    assert (found.first, found.cells.tolist()) == (33, [12, 1])
    assert rows(sample, 1, 100).cells.tolist() == sample.cells.tolist()
    near = rows(sample, 1, 2)
    assert (near.first, near.cells.tolist()) == (99, [0, 5])
    assert len(rows(sample, 50, 100).cells) == 0


def test_rows_of_every_size_hold_the_same_total():
    rng = random.Random(3)
    bids = {1000 - i: rng.randint(1, 9999) for i in range(1, 201)}
    asks = {1000 + i: rng.randint(1, 9999) for i in range(0, 200)}
    sample = take(book(bids, asks))
    assert sample is not None and len(sample.cells) == 400
    total = sum(bids.values()) + sum(asks.values())
    for row in (1, 2, 5, 10, 20, 50):  # 800 to 1199 divides by all of them
        assert int(rows(sample, row, 1000).cells.sum()) == total


def test_a_very_large_quantity_is_capped_not_wrapped():
    sample = take(book({100: 2**40}, {101: 1}))
    assert sample is not None and sample.cells.tolist() == [2**32 - 1, 1]
    assert rows(sample, 1, 10).cells[0] == 2**32 - 1


def _sample(size: int) -> heatmap.Sample:
    return heatmap.Sample(100, np.array([size, 1], dtype=np.uint32), 100, 101)


def test_a_column_is_the_book_at_the_end_of_its_second():
    heat = Heatmap()
    a, b = _sample(1), _sample(2)
    heat.advance(5_200, None)  # the first event only starts the clock
    assert not heat.ends_a_second(5_900) and heat.ends_a_second(6_000)
    heat.advance(5_900, a)
    assert not heat.columns
    heat.advance(6_050, a)
    heat.advance(8_010, b)  # no change during second 7: the same book rested through it
    assert [(c.start_ms, c.sample) for c in heat.columns] == [(5_000, a), (6_000, b), (7_000, b)]


def test_an_unproven_second_has_no_column():
    heat = Heatmap()
    heat.advance(1_000, None)
    heat.advance(2_000, _sample(1))
    heat.advance(5_000, None)
    heat.advance(6_000, _sample(2))
    assert [c.start_ms for c in heat.columns] == [1_000, 5_000]


def test_an_older_event_changes_nothing():
    heat = Heatmap()
    heat.advance(9_000, None)
    heat.advance(3_000, _sample(1))
    assert not heat.columns
    heat.advance(10_000, _sample(1))
    assert [c.start_ms for c in heat.columns] == [9_000]


def test_old_columns_are_dropped_and_readers_go_on_from_where_they_were():
    heat = Heatmap(keep_seconds=5)
    heat.advance(0, None)
    for second in range(1, 21):
        heat.advance(second * 1_000, _sample(second))
    assert [c.start_ms // 1000 for c in heat.columns] == [15, 16, 17, 18, 19]
    assert [c.start_ms // 1000 for c in heat.after(16_000, 2)] == [17, 18]
    assert [c.start_ms // 1000 for c in heat.after(-1, 100)] == [15, 16, 17, 18, 19]
    assert heat.after(19_000, 5) == []
    heat.advance(10_000_000, _sample(1))  # a long silence does not make a long list
    assert len(heat.columns) == 5
