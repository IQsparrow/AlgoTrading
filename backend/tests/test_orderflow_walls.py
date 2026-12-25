"""Liquidity walls (OF-901): traded and withdrawn told apart, and nothing known too early."""

from __future__ import annotations

import random

import numpy as np
import pytest

from app.orderflow.flow import TradeFlow
from app.orderflow.heatmap import Column, Heatmap, Sample
from app.orderflow.types import TradePrint
from app.orderflow.walls import (
    FULL_MS,
    REACH,
    Kind,
    Walls,
    concentration,
    distance,
    near,
    quantity,
    score,
)

T0 = 1_766_600_000_000
BID, ASK = 364_000, 364_001
LOW = BID - 400


def sample(walls: dict[int, int], small: int = 10) -> Sample:
    """100 levels on each side, three of them of 100 and the rest small, and the given ones."""
    cells = np.zeros(802, dtype=np.uint32)
    cells[301:501] = small
    cells[301:304] = cells[498:501] = 100
    for price, qty in walls.items():
        cells[price - LOW] = qty
    return Sample(LOW, cells, BID, ASK)


class Run:
    """Feeds one second after the other."""

    def __init__(self) -> None:
        self.walls, self.second = Walls(), 0

    def see(self, walls: dict[int, int], seconds: int = 1, *, sold=None, bought=None, whole=True):
        for _ in range(seconds):
            traded = {p: [0, q] for p, q in (sold or {}).items()}
            traded |= {p: [q, 0] for p, q in (bought or {}).items()}
            at = T0 + self.second * 1000
            self.walls.step(Column(at, sample(walls)), traded, whole, at + 2000)
            self.second += 1
        return self

    def skip(self, seconds: int):
        self.second += seconds
        return self

    @property
    def kinds(self) -> list[str]:
        return [e.kind.value.removeprefix("WALL_") for e in self.walls.events]


WALL = BID - 20


def _wall(run: Run, price: int = WALL, side: str = "BID"):
    return run.walls.standing[(side, price)]


def test_a_wall_counts_after_five_seconds():
    run = Run().see({}, 10).see({WALL: 1000}, 4)
    assert not run.walls.confirmed and not run.walls.events
    run.see({WALL: 1000})
    (event,) = run.walls.events
    wall = _wall(run)
    assert event.kind is Kind.CREATED and wall.since_known
    assert (wall.since_ms, event.at_ms) == (T0 + 10_000, T0 + 15_000)
    assert event.known_ms == T0 + 16_000  # one second is left for its trades
    assert event.distance == 20.5 == distance(sample({}), WALL)
    run2 = Run().see({}, 10).see({WALL: 1000}, 4).see({}, 5)
    assert not run2.walls.standing and not run2.walls.events


def test_an_ordinary_level_is_no_wall():
    run = Run().see({}, 30)
    assert run.walls.thresholds == {"BID": 100.0, "ASK": 100.0} and not run.walls.standing


def test_withdrawn_is_what_did_not_trade():
    run = Run().see({}, 10).see({WALL: 50_000}, 6).see({WALL: 10_000}, sold={WALL: 15_000})
    wall = run.walls.standing.get(("BID", WALL)) or run.walls.ended[-1]
    assert (wall.total.traded, wall.total.withdrawn) == (15_000, 25_000)
    event = next(e for e in run.walls.events if e.kind is Kind.WITHDRAWN)
    assert (event.before, event.qty) == (50_000, 10_000)
    assert (event.changes.traded, event.changes.withdrawn) == (15_000, 25_000)


def test_buying_at_a_bid_does_not_explain_its_fall():
    run = Run().see({}, 10).see({WALL: 5000}, 6).see({WALL: 1000}, bought={WALL: 4000})
    assert run.walls.events[1].kind is Kind.WITHDRAWN


def test_an_ask_wall_is_taken_by_buyers():
    price = ASK + 7
    run = Run().see({}, 10).see({price: 5000}, 6).see({price: 0}, bought={price: 5000}).see({})
    assert run.kinds == ["CREATED", "REDUCED", "EXPIRED"]
    wall = run.walls.ended[-1]
    assert (wall.side, wall.end, wall.total.traded, wall.total.withdrawn) == (
        "ASK",
        "traded",
        5000,
        0,
    )


def test_the_book_may_follow_a_trade_in_the_next_second():
    run = Run().see({}, 10).see({WALL: 5000}, 6)
    run.see({WALL: 5000}, sold={WALL: 2000}).see({WALL: 3000})
    total = _wall(run).total
    assert (total.traded, total.withdrawn, total.replenished, total.added) == (2000, 0, 0, 0)
    assert run.kinds == ["CREATED", "REDUCED"]


def test_replenished_after_a_trade():
    run = Run().see({}, 10).see({WALL: 5000}, 6)
    run.see({WALL: 3000}, sold={WALL: 2000}).see({WALL: 4500})
    assert (_wall(run).total.replenished, _wall(run).total.added) == (1500, 0)
    assert run.kinds == ["CREATED", "REDUCED", "REPLENISHED"]
    # More than was taken, or too late after it, is new quantity.
    run.see({WALL: 6500})
    assert (_wall(run).total.replenished, _wall(run).total.added) == (2000, 1500)
    late = Run().see({}, 10).see({WALL: 5000}, 6).see({WALL: 3000}, sold={WALL: 2000})
    late.see({WALL: 3000}, 11).see({WALL: 4500})
    assert (_wall(late).total.replenished, _wall(late).total.added) == (0, 1500)
    assert late.kinds[-1] == "UPDATED"


def test_a_quantity_that_trades_and_stays_was_replenished():
    run = Run().see({}, 10).see({WALL: 5000}, 6).see({WALL: 5000}, sold={WALL: 3000})
    assert _wall(run).total.replenished == 0  # the fall may still come
    run.see({WALL: 5000})
    assert _wall(run).total.replenished == 3000 and run.kinds == ["CREATED", "REPLENISHED"]


def test_persistence_is_the_time_above_the_threshold():
    run = Run().see({}, 10).see({WALL: 1000}, 15).see({}, 3)
    wall = run.walls.ended[-1]
    assert (wall.above_ms, wall.since_ms - T0, wall.ended_ms - T0) == (15_000, 10_000, 26_000)
    assert wall.end == "withdrawn"


@pytest.mark.parametrize(
    ("later", "price", "size", "moved"),
    [
        (1, WALL - 100, 900, True),
        (0, WALL - 1, 1000, True),
        (4, WALL - 100, 1250, True),
        (6, WALL - 100, 900, False),  # too late
        (1, WALL - 101, 900, False),  # too far
        (1, WALL - 50, 700, False),  # another size
    ],
)
def test_a_wall_that_moved(later, price, size, moved):
    run = Run().see({}, 10).see({WALL: 1000}, 10).see({}, later).see({price: size}, 6)
    old, new = run.walls.ended[-1], _wall(run, price)
    assert (old.moved_to, new.moved_from) == ((price, WALL) if moved else (None, None))
    assert ("MIGRATED" in run.kinds) is moved


def test_a_wall_that_was_traded_away_did_not_move():
    run = Run().see({}, 10).see({WALL: 1000}, 10).see({}, sold={WALL: 1000})
    run.see({WALL - 50: 1000}, 6)
    assert "MIGRATED" not in run.kinds


def test_missing_trades_leave_a_fall_unexplained():
    run = Run().see({}, 10).see({WALL: 5000}, 6).see({WALL: 1000}, whole=False)
    assert _wall(run).total.unexplained == 4000 and _wall(run).total.withdrawn == 0
    assert run.kinds == ["CREATED", "REDUCED"]
    # The trades are fetched from the venue afterwards.
    at = T0 + 16_500
    run.walls._read_ms = T0 + 16_000
    run.walls.add(TradePrint(1, WALL, 3000, 3000, "SELL", at, at, "test"))
    assert (_wall(run).total.traded, _wall(run).total.unexplained) == (3000, 1000)


def test_a_hole_in_the_book():
    run = Run().see({}, 10).see({WALL: 5000}, 6).skip(5).see({WALL: 2000})
    assert _wall(run).total.unexplained == 3000
    run.skip(61).see({WALL: 2000}, 5)
    assert run.walls.ended[-1].end == "unseen"
    assert run.walls.ended[-1].ended_ms == T0 + 22_000  # when it was last seen
    assert not _wall(run).since_known  # it stood there when the book came back


def test_a_wall_ends_when_its_price_leaves_the_known_book():
    run = Run().see({}, 10).see({WALL: 5000}, 6)
    moved = Sample(LOW + 370, sample({WALL: 5000}).cells[370:], BID, ASK)
    assert quantity(moved, "BID", LOW) is None
    run.walls.step(Column(T0 + 16_000, moved), {}, True, T0 + 18_000)
    assert _wall(run).qty == 5000
    away = Sample(BID - 10, sample({}).cells[390:], BID, ASK)
    run.walls.step(Column(T0 + 17_000, away), {}, True, T0 + 19_000)
    assert run.walls.ended[-1].end == "unseen"


def test_what_rests_on_the_other_side_is_not_the_wall():
    book = sample({WALL: 5000})
    assert quantity(book, "BID", WALL) == 5000 and quantity(book, "ASK", WALL) == 0


def test_the_parts_of_the_score():
    assert (score(1, 0, REACH).total, score(1, 0, REACH).size) == (10, 10)
    assert score(4, 0, REACH).total == score(9, 0, REACH).total == 40
    assert score(0, FULL_MS, REACH).total == 30 and score(0, FULL_MS // 2, REACH).total == 15
    assert score(0, 0, 0).total == 30 and score(0, 0, 2 * REACH).total == 0
    assert score(4, FULL_MS, 0).total == 100


def test_concentration():
    assert concentration(np.array([10, 10, 60, 20], dtype=np.uint32)) == 0.6
    assert concentration(np.zeros(3, dtype=np.uint32)) is None
    low, cells = near(sample({}), "BID", 50)
    assert (low, len(cells)) == (BID - 50, 51)


def _random_day(seed: int = 3):
    """Books and trades of ten minutes, with large levels that come, trade and go."""
    pick, big, flow, heat, walls = random.Random(seed), {}, TradeFlow(), Heatmap(), Walls()
    number = 0
    for n in range(6000):
        at = T0 + n * 100
        if pick.random() < 0.02:
            big[pick.choice((BID, ASK)) + pick.randint(-90, 90)] = pick.randint(100, 9000)
        if big and pick.random() < 0.02:
            big[pick.choice(list(big))] += pick.randint(100, 4000)
        if big and pick.random() < 0.02:
            del big[pick.choice(list(big))]
        yield_now = sample({p: q for p, q in big.items() if p <= BID or p >= ASK})
        heat.advance(at, yield_now)
        walls.follow(heat, flow)
        if pick.random() < 0.1:
            number += 1
            price = pick.choice(list(big) or [BID])
            side = "SELL" if price <= BID else "BUY"
            qty = min(big.get(price, 5), pick.randint(1, 3000))
            trade = TradePrint(number, price, qty, qty, side, at, at, "test")
            flow.add(trade)
            walls.add(trade)
            if price in big:
                big[price] = max(1, big[price] - qty)
        yield walls


def test_the_quantities_add_up():
    checked = 0
    *_, walls = _random_day()
    for wall in [*walls.standing.values(), *walls.ended]:
        t = wall.total
        put, gone = t.added + t.replenished, t.traded + t.withdrawn + t.unexplained
        assert wall.qty - wall.late == wall.start + put - gone
        checked += 1
    assert checked > 20 and {e.kind for e in walls.events} >= set(Kind) - {Kind.MIGRATED}


def test_no_event_changes_or_comes_early():
    full: list = []
    for walls in _random_day():
        full = list(walls.events)
    for n, walls in enumerate(_random_day()):
        if n in (700, 2900, 4500):
            now = T0 + n * 100
            assert list(walls.events) == [e for e in full if e.known_ms <= now][-500:]
            assert all(e.known_ms > e.at_ms for e in walls.events)
