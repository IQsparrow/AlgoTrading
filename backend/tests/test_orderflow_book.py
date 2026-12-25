"""Order book reconstruction and its sequence checks (docs/orderflow/TEST_PLAN.md, OF-201)."""

from __future__ import annotations

import random
from decimal import Decimal

import pytest

from app.orderflow.adapters.mock import MOCK_INSTRUMENT, MockAdapter
from app.orderflow.book import BookBuilder, BookStatus, RefreshResult
from app.orderflow.types import DepthSnapshot, DepthUpdate, InvalidData, Level

STALE = 5_000


def snap(last: int, bids: list[Level], asks: list[Level]) -> DepthSnapshot:
    return DepthSnapshot(last, tuple(bids), tuple(asks), 0, 0)


def up(first: int, final: int, prev: int, bids=(), asks=(), at: int = 1000) -> DepthUpdate:
    return DepthUpdate(first, final, prev, tuple(bids), tuple(asks), at, at)


def synced() -> BookBuilder:
    """Snapshot at 100, joined by the event that spans it (98 to 102)."""
    builder = BookBuilder()
    builder.on_update(up(98, 102, 97, bids=[(10, 5)]))
    assert builder.on_snapshot(snap(100, [(10, 4), (9, 7)], [(11, 3), (12, 8)]))
    return builder


def test_snapshot_then_the_event_that_spans_it():
    builder = synced()
    assert builder.synced and builder.status(1000, STALE) is BookStatus.VALID
    assert (builder.book.best_bid, builder.book.best_ask) == (10, 11)
    assert builder.book.bids == {10: 5, 9: 7}  # the event replaced 4 with 5: absolute, not added


def test_events_before_the_snapshot_are_dropped():
    builder = BookBuilder()
    builder.on_update(up(80, 90, 79, bids=[(10, 999)]))
    builder.on_update(up(91, 101, 90, asks=[(12, 0)]))
    assert builder.on_snapshot(snap(100, [(10, 4)], [(11, 3), (12, 8)]))
    assert builder.book.bids == {10: 4}
    assert builder.book.asks == {11: 3}  # quantity zero removed the level


def test_incremental_update_replaces_and_deletes_levels():
    builder = synced()
    builder.on_update(up(103, 104, 102, bids=[(9, 0), (8, 6)], asks=[(11, 1)]))
    assert builder.book.bids == {10: 5, 8: 6}
    assert builder.book.asks == {11: 1, 12: 8}
    builder.on_update(up(105, 105, 104, bids=[(7, 0)]))  # removing a level never held is normal
    assert builder.synced and builder.gaps == 0


def test_a_duplicate_or_older_event_changes_nothing():
    builder = synced()
    event = up(103, 104, 102, bids=[(9, 1)])
    builder.on_update(event)
    builder.on_update(event)
    builder.on_update(up(99, 101, 98, bids=[(9, 500)]))
    assert builder.book.bids[9] == 1
    assert builder.ignored == 2 and builder.synced


def test_a_missing_event_drops_the_book_until_a_new_snapshot():
    builder = synced()
    builder.on_update(up(106, 108, 105, bids=[(10, 9)]))  # 103 to 105 never arrived
    assert builder.gaps == 1
    assert builder.status(1000, STALE) is BookStatus.GAP_DETECTED
    assert builder.book.best_bid is None  # never left looking valid
    assert builder.needs_snapshot
    assert builder.on_snapshot(snap(107, [(10, 2)], [(11, 2)]))
    assert builder.status(1000, STALE) is BookStatus.VALID
    assert builder.book.bids == {10: 9}  # the kept event spans the new snapshot


def test_a_snapshot_older_than_the_stream_is_refused():
    builder = BookBuilder()
    builder.on_update(up(200, 205, 199))
    assert builder.on_snapshot(snap(150, [(10, 1)], [(11, 1)])) is False
    assert builder.status(1000, STALE) is BookStatus.RESYNCING
    assert builder.on_snapshot(snap(203, [(10, 1)], [(11, 1)]))
    assert builder.synced


def test_a_snapshot_newer_than_every_event_waits_for_the_one_that_spans_it():
    builder = BookBuilder()
    builder.on_update(up(90, 95, 89))
    assert builder.on_snapshot(snap(100, [(10, 1)], [(11, 1)]))
    assert builder.status(1000, STALE) is BookStatus.RESYNCING  # loaded, not proven yet
    builder.on_update(up(96, 99, 95))
    assert not builder.synced
    builder.on_update(up(100, 103, 99))
    assert builder.synced


def test_a_crossed_book_is_thrown_away():
    builder = synced()
    builder.on_update(up(103, 103, 102, bids=[(11, 1)]))  # a bid at the best ask
    assert builder.crossed_books == 1
    assert not builder.synced and builder.book.bids == {}


def test_an_empty_book_has_no_prices():
    builder = BookBuilder()
    builder.on_update(up(1, 5, 0))
    builder.on_snapshot(snap(3, [], []))
    assert builder.book.best_bid is None and builder.book.best_ask is None
    assert not builder.book.crossed()


def test_a_quiet_book_becomes_stale_and_recovers():
    builder = synced()
    assert builder.status(1000 + STALE + 1, STALE) is BookStatus.STALE
    builder.on_update(up(103, 103, 102, at=9000))
    assert builder.status(9000, STALE) is BookStatus.VALID


def test_a_reconnect_starts_from_nothing():
    builder = synced()
    builder.reset("disconnected")
    assert builder.status(1000, STALE) is BookStatus.RESYNCING
    builder.on_update(up(500, 510, 499))
    assert builder.on_snapshot(snap(505, [(10, 1)], [(11, 1)]))
    assert builder.synced


def test_the_waiting_buffer_is_bounded():
    builder = BookBuilder(max_buffer=3)
    for i in range(1, 5):
        builder.on_update(up(i, i, i - 1))
    assert builder.on_snapshot(snap(2, [(10, 1)], [(11, 1)])) is False  # event 2 was let go
    assert builder.on_snapshot(snap(4, [(10, 1)], [(11, 1)]))


@pytest.mark.parametrize("bad", ["-1", "abc", "1.005", "NaN", 1.5, None, True])
def test_prices_off_the_grid_or_not_numbers_are_refused(bad):
    with pytest.raises(InvalidData):
        MOCK_INSTRUMENT.ticks(bad)


def test_prices_are_exact_ticks():
    assert MOCK_INSTRUMENT.ticks("3643.29") == 364329
    assert MOCK_INSTRUMENT.price_text(364329) == "3643.29"
    assert MOCK_INSTRUMENT.steps("0.003") == 3
    assert MOCK_INSTRUMENT.tick_size == Decimal("0.01")


def test_a_rebuilt_book_equals_the_venue_book_after_every_event():
    """The mock keeps its own full book: ours must match it exactly, through a gap."""
    venue = MockAdapter(now_ms=lambda: 0, seed=11)
    builder = BookBuilder()
    rng = random.Random(3)
    for step in range(3000):
        event = venue.next_update()
        if step > 50 and rng.random() < 0.01:
            continue  # lost on the way
        builder.on_update(event)
        if builder.needs_snapshot:
            snapshot = DepthSnapshot(
                venue._update_id, tuple(venue._bids.items()), tuple(venue._asks.items()), 0, 0
            )
            assert builder.on_snapshot(snapshot)
        if builder.synced:
            assert builder.book.bids == venue._bids and builder.book.asks == venue._asks
    assert builder.gaps > 10 and builder.crossed_books == 0 and builder.synced


# --- the range a snapshot covers, and renewing it (OF-203) ---


def limited(last: int, bids: list[Level], asks: list[Level]) -> DepthSnapshot:
    """A snapshot the venue cut at its limit: nothing is known outside its prices."""
    return DepthSnapshot(last, tuple(bids), tuple(asks), 0, 0, False, False)


def ranged(problems: list | None = None) -> BookBuilder:
    """Bids known from 90 to 100, asks from 101 to 111."""
    builder = BookBuilder(on_problem=None if problems is None else lambda *p: problems.append(p))
    builder.on_update(up(98, 102, 97))
    bids, asks = [(p, 1) for p in range(90, 101)], [(p, 1) for p in range(101, 112)]
    assert builder.on_snapshot(limited(100, bids, asks))
    return builder


def test_a_limited_snapshot_says_what_range_it_covers():
    assert (ranged().known_low, ranged().known_high) == (90, 111)
    assert (synced().known_low, synced().known_high) == (None, None)  # a complete one: no edge


def test_nearing_the_edge_asks_for_a_new_snapshot():
    builder = ranged()
    assert not builder.near_edge
    builder.on_update(up(103, 103, 102, bids=[(p, 0) for p in range(94, 101)]))
    assert not builder.near_edge  # best bid 93: 3 of 10 left
    builder.on_update(up(104, 104, 103, bids=[(93, 0)]))
    assert builder.near_edge and builder.synced  # best bid 92: 2 of 10 left


def test_a_price_that_leaves_the_known_range_drops_the_book():
    """An older order may rest at 89 and be missing here, so 88 may not be the best bid."""
    problems: list = []
    builder = ranged(problems)
    builder.on_update(up(103, 103, 102, bids=[(p, 0) for p in range(90, 101)] + [(88, 5)]))
    assert not builder.synced and builder.status(1000, STALE) is BookStatus.GAP_DETECTED
    assert [p[0] for p in problems] == ["out_of_range"]


def test_a_refresh_swaps_the_book_without_a_pause():
    builder = ranged()
    assert builder.begin_refresh()
    builder.on_update(up(103, 106, 102, bids=[(100, 7)]))
    builder.on_update(up(107, 109, 106, bids=[(99, 8)]))
    # Taken at 105, inside the first event; the second one is newer than it.
    newer = limited(
        105, [(p, 1) for p in range(80, 100)] + [(100, 7)], [(p, 1) for p in range(101, 121)]
    )
    assert builder.refresh(newer) == RefreshResult("done", 0)
    assert builder.synced and builder.book.bids[99] == 8 and builder.book.bids[100] == 7
    assert (builder.known_low, builder.known_high) == (80, 120)
    builder.on_update(up(110, 110, 109, bids=[(98, 3)]))  # the chain goes on
    assert builder.synced and builder.gaps == 0


def test_a_refresh_counts_and_corrects_levels_that_were_wrong():
    builder = ranged()
    builder.book.bids[95] = 400  # a fault in our book
    del builder.book.asks[105]
    assert builder.begin_refresh()
    right = limited(102, [(p, 1) for p in range(85, 101)], [(p, 1) for p in range(101, 112)])
    # 85 to 89 were never known to us, so they are not differences.
    assert builder.refresh(right) == RefreshResult("done", 2)
    assert builder.book.bids[95] == 1 and builder.book.asks[105] == 1


def test_a_refresh_waits_for_the_stream_and_refuses_an_old_snapshot():
    builder = ranged()
    assert builder.begin_refresh()
    ahead = limited(104, [(100, 2)], [(101, 2)])
    assert builder.refresh(ahead).status == "early"
    assert builder.refresh(limited(101, [(100, 2)], [(101, 2)])).status == "old"
    builder.on_update(up(103, 105, 102, bids=[(100, 3)]))
    assert builder.refresh(ahead).status == "done" and builder.book.bids == {100: 3}


def test_a_refresh_is_dropped_with_the_book():
    assert BookBuilder().begin_refresh() is False
    builder = ranged()
    assert builder.begin_refresh()
    builder.on_update(up(200, 201, 199))  # a gap
    assert builder.refresh(limited(200, [(100, 2)], [(101, 2)])).status == "dropped"
    assert not builder.synced


def test_problems_are_reported_with_the_ids_around_the_hole():
    problems: list = []
    builder = ranged(problems)
    builder.on_update(up(106, 108, 105))
    assert problems == [("gap", "an event is missing from the stream", 102, 106)]


def test_a_venue_with_a_limited_snapshot_stays_exact_while_the_price_travels():
    """The venue shows 25 levels a side of a deep book. The price walks far beyond the first
    snapshot, and inside the known range our book must equal the venue's at every step."""
    rng = random.Random(5)
    mid, last = 1000, 100
    bids = {p: 1 for p in range(500, mid)}
    asks = {p: 1 for p in range(mid + 1, 1500)}

    def snapshot() -> DepthSnapshot:
        return limited(last, sorted(bids.items())[-25:], sorted(asks.items())[:25])

    builder, refreshes, lowest = BookBuilder(), 0, mid
    for _ in range(4000):
        mid += rng.choice((-1, -1, 0, 1)) if mid > 700 else 1
        lowest = min(lowest, mid)
        changed_bids = {p: 0 for p in bids if p >= mid} | {
            mid - rng.randint(1, 8): rng.randint(1, 9)
        }
        changed_asks = {p: 0 for p in asks if p <= mid} | {
            mid + rng.randint(1, 8): rng.randint(1, 9)
        }
        for book, changes in ((bids, changed_bids), (asks, changed_asks)):
            for price, qty in changes.items():
                if qty:
                    book[price] = qty
                else:
                    book.pop(price, None)
        builder.on_update(
            up(last + 1, last + 2, last, list(changed_bids.items()), list(changed_asks.items()))
        )
        last += 2
        if builder.needs_snapshot:
            builder.on_snapshot(snapshot())
        elif builder.near_edge:
            assert builder.begin_refresh()
            assert builder.refresh(snapshot()) == RefreshResult("done", 0)
            refreshes += 1
        if builder.synced:
            assert builder.book.top(5) == (
                sorted(bids.items(), reverse=True)[:5],
                sorted(asks.items())[:5],
            )
            low, high = builder.known_low, builder.known_high
            assert low is not None and high is not None
            assert {p: q for p, q in builder.book.bids.items() if p >= low} == {
                p: q for p, q in bids.items() if p >= low
            }
            assert {p: q for p, q in builder.book.asks.items() if p <= high} == {
                p: q for p, q in asks.items() if p <= high
            }
    assert lowest < 800 and refreshes > 10
