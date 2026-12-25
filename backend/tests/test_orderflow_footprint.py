"""Footprint rows, point of control and imbalances with known answers (OF-501)."""

from __future__ import annotations

import random

from app.orderflow.flow import HOUR, MINUTE, TradeFlow
from app.orderflow.footprint import Footprint, Mark, imbalances, point_of_control
from app.orderflow.types import TradePrint


def trade(number: int, side: str, qty: int, price: int = 100, at: int = 0) -> TradePrint:
    return TradePrint(number, price, qty, qty, side, at, at, "aggTrade")  # type: ignore[arg-type]


def fill(*trades: TradePrint, **options) -> Footprint:
    made = Footprint(TradeFlow(), **options)
    for one in trades:
        if made.flow.add(one):
            made.add(one)
    return made


def rows(made: Footprint, start: int = 0, interval: int = MINUTE, size: int = 1) -> list[tuple]:
    return [(r.row, r.buy, r.sell) for r in made.bar(start, interval, size, 3, 0).rows]


def test_rows_of_one_bar():
    made = fill(trade(1, "BUY", 2), trade(2, "SELL", 1), trade(3, "BUY", 3, 101))
    assert rows(made) == [(100, 2, 1), (101, 3, 0)]  # volume 3 and 3, delta +1 and +3
    bar = made.bar(0, MINUTE, 1, 3, 0).bar
    assert (bar.buy, bar.sell, bar.trades, bar.open, bar.close) == (5, 1, 3, 100, 101)


def test_price_rows_and_longer_bars_are_sums_of_the_same_trades():
    made = fill(
        trade(1, "BUY", 2, 99), trade(2, "SELL", 1, 100), trade(3, "BUY", 4, 104, MINUTE + 1)
    )
    assert rows(made, size=5) == [(19, 2, 0), (20, 0, 1)]
    assert rows(made, interval=5 * MINUTE, size=5) == [(19, 2, 0), (20, 4, 1)]
    assert rows(made, start=2 * MINUTE) == [] and made.bar(2 * MINUTE, MINUTE, 1, 3, 0).poc is None


def test_a_repeated_trade_counts_once_and_a_late_one_joins_its_own_bar():
    made = fill(
        trade(1, "BUY", 2),
        trade(1, "BUY", 2),
        trade(3, "BUY", 1, 105, MINUTE + 1),
        trade(2, "SELL", 7, 98, 30),
    )
    assert rows(made) == [(98, 0, 7), (100, 2, 0)]
    assert rows(made, start=MINUTE) == [(105, 1, 0)]


def test_point_of_control_and_its_ties():
    assert point_of_control({100: (3, 0), 101: (2, 2), 102: (1, 0)}) == 101
    assert point_of_control({100: (5, 0), 101: (0, 5), 102: (1, 0)}) == 101  # nearest the middle
    assert point_of_control({100: (5, 0), 101: (1, 0), 102: (0, 5)}) == 100  # then the lower
    assert point_of_control({}) is None


def test_imbalance_inside_a_row():
    assert imbalances({100: (9, 3)}, 3, 0) == {100: Mark.SAME_BUY}
    assert imbalances({100: (8, 3)}, 3, 0) == {}
    assert imbalances({100: (3, 9)}, 3, 0) == {100: Mark.SAME_SELL}
    assert imbalances({100: (9, 3)}, 3, 10) == {}  # too little traded


def test_diagonal_imbalance_looks_one_row_away():
    assert imbalances({100: (3, 3), 101: (9, 9)}, 3, 0) == {101: Mark.DIAGONAL_BUY}
    assert imbalances({100: (9, 9), 101: (3, 3)}, 3, 0) == {100: Mark.DIAGONAL_SELL}
    assert imbalances({100: (3, 4), 101: (9, 9)}, 3, 0) == {}


def test_no_diagonal_comparison_past_the_ends_of_the_bar():
    # Buying at the lowest row and selling at the highest have nothing to be compared with.
    assert imbalances({100: (5, 5)}, 3, 0) == {}
    # A quiet row inside the bar is a real zero.
    found = imbalances({100: (5, 5), 102: (5, 5)}, 3, 0)
    assert found == {100: Mark.DIAGONAL_SELL, 102: Mark.DIAGONAL_BUY}


def test_three_in_a_row_are_stacked_two_are_not():
    three = {100: (1, 1), 101: (9, 3), 102: (9, 3), 103: (9, 9)}
    assert [bool(m & Mark.STACKED_BUY) for _, m in sorted(imbalances(three, 3, 0).items())] == [
        True,
        True,
        True,
    ]
    two = {100: (1, 1), 101: (9, 3), 102: (9, 9)}
    assert not any(m & Mark.STACKED_BUY for m in imbalances(two, 3, 0).values())
    broken = {100: (1, 1), 101: (9, 3), 102: (9, 3), 104: (9, 1), 105: (9, 9)}
    marks = imbalances(broken, 3, 0)
    assert not any(m & Mark.STACKED_BUY for m in marks.values())
    down = {100: (9, 9), 101: (3, 9), 102: (3, 9), 103: (1, 1)}
    assert [r for r, m in imbalances(down, 3, 0).items() if m & Mark.STACKED_SELL] == [
        100,
        101,
        102,
    ]


def test_heads_name_quiet_partial_and_forming_bars():
    made = fill(
        trade(1, "BUY", 1, at=10),
        trade(2, "BUY", 1, at=2 * MINUTE),
        trade(5, "BUY", 1, at=4 * MINUTE),  # 3 and 4 never came
    )
    found = made.heads(MINUTE, 10, 5 * MINUTE + 1)
    assert [(h.start_ms // MINUTE, h.changed, h.complete, h.forming) for h in found] == [
        (0, 1, False, False),  # the feed began inside it
        (1, 0, True, False),
        (2, 2, False, False),
        (3, 0, False, False),
        (4, 3, False, False),
        (5, 0, True, True),
    ]
    assert len(made.heads(MINUTE, 2, 5 * MINUTE)) == 2
    assert Footprint(TradeFlow()).heads(MINUTE, 5, 0) == []


def test_old_minutes_are_dropped_and_a_cut_bar_is_not_complete():
    made = fill(
        *(trade(n + 1, "BUY", 1, at=n * MINUTE) for n in range(0, 200)), keep_ms=90 * MINUTE
    )
    heads = made.heads(HOUR, 24, 199 * MINUTE)
    assert [(h.start_ms // HOUR, h.complete) for h in heads] == [(1, False), (2, True), (3, True)]
    assert made.bar(0, HOUR, 1, 3, 0).rows == []


def test_traded_covers_whole_minutes():
    made = fill(
        trade(1, "BUY", 1, 100, 0),
        trade(2, "BUY", 2, 101, MINUTE),
        trade(3, "SELL", 4, 101, 2 * MINUTE),
    )
    assert made.traded(MINUTE + 30_000, 1) == {101: (2, 4)}
    assert made.traded(0, 100) == {1: (3, 4)}


def test_rows_add_up_to_the_bars_of_the_flow_for_every_length_and_row():
    rng = random.Random(5)
    trades, at, price = [], 0, 10_000
    for number in range(1, 4_001):
        at += rng.randrange(0, 9_000)
        price += rng.randrange(-6, 7)
        trades.append(trade(number, rng.choice(["BUY", "SELL"]), rng.randrange(1, 900), price, at))
    made = fill(*trades)
    for interval in (MINUTE, 3 * MINUTE, 15 * MINUTE, HOUR):
        series = made.flow.series(interval, 500, at)
        assert [h.start_ms for h in made.heads(interval, 500, at)] == [
            r.bar.start_ms for r in series
        ]
        for size in (1, 7, 50):
            for row in series:
                found = made.bar(row.bar.start_ms, interval, size, 3, 0)
                assert found.bar == row.bar
                assert sum(r.buy for r in found.rows) == row.bar.buy
                assert sum(r.sell for r in found.rows) == row.bar.sell
                if found.rows:
                    assert found.rows[0].row == row.bar.low // size
                    assert found.rows[-1].row == row.bar.high // size
