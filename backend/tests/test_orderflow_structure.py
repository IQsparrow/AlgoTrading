"""Fair value gaps, swings, breaks and candidates (OF-902). Each figure has its known time."""

from __future__ import annotations

import random

from app.orderflow.flow import MINUTE, Bar
from app.orderflow.structure import (
    Candle,
    absorptions,
    breaks,
    divergences,
    gaps,
    swings,
)

T0 = 1_766_600_040_000


def candles(rows, *, cvd=None, missing=()) -> list[Candle]:
    """Rows of (high, low) or (high, low, close); None is a bar without a trade."""
    out = []
    for n, row in enumerate(rows):
        bar = Bar(T0 + n * MINUTE)
        if row is not None:
            high, low, close = (*row, row[1])[:3]
            bar = Bar(bar.start_ms, 1, 1, 2, close, high, low, close)
        out.append(
            Candle(bar, bar.start_ms + MINUTE, n not in missing, 0 if cvd is None else cvd[n])
        )
    return out


def end(n: int) -> int:
    """The end of bar n."""
    return T0 + (n + 1) * MINUTE


def highs(*values: int, cvd=None) -> list[Candle]:
    return candles([(v, 0) for v in values], cvd=cvd)


def test_a_fair_value_gap_and_its_state():
    bars = [(100, 95), (104, 99), (108, 102)]
    (gap,) = gaps(candles(bars))
    assert (gap.way, gap.low, gap.high, gap.state) == ("UP", 100, 102, "OPEN")
    assert (gap.start_ms, gap.known_ms) == (T0 + MINUTE, end(2))
    (gap,) = gaps(candles([*bars, (107, 101)]))
    assert (gap.state, gap.left, gap.touched_ms) == ("PARTLY", (100, 101), end(3))
    (gap,) = gaps(candles([*bars, (107, 101), (106, 103), (104, 100)]))
    assert (gap.state, gap.touched_ms, gap.filled_ms) == ("FILLED", end(3), end(5))


def test_a_gap_downwards():
    found = gaps(candles([(110, 105), (106, 99), (102, 98), (103, 97), (106, 101)]))
    first = found[0]
    assert (first.way, first.low, first.high) == ("DOWN", 102, 105)
    assert (first.state, first.touched_ms, first.filled_ms) == ("FILLED", end(3), end(4))


def test_no_gap_without_every_trade():
    bars = [(100, 95), (104, 99), (108, 102)]
    assert gaps(candles(bars), least=3) == []
    for n in range(3):
        assert gaps(candles(bars, missing={n})) == []
        assert gaps(candles([None if i == n else row for i, row in enumerate(bars)])) == []
    (gap,) = gaps(candles([*bars, (110, 104)], missing={3}))
    assert gap.state == "OPEN" and not gap.certain


def test_a_swing_is_known_two_bars_later():
    found = [s for s in swings(highs(1, 2, 5, 3, 2), 2) if s.kind == "HIGH"]
    assert [(s.price, s.at_ms, s.known_ms) for s in found] == [(5, T0 + 2 * MINUTE, end(4))]
    assert not [s for s in swings(highs(1, 2, 5, 3), 2) if s.kind == "HIGH"]


def test_equal_highs_and_quiet_bars():
    found = [s for s in swings(highs(1, 2, 5, 5, 2, 1), 2) if s.kind == "HIGH"]
    assert [s.at_ms for s in found] == [T0 + 2 * MINUTE]  # the first of the two
    quiet = candles([(1, 0), (2, 0), (5, 0), None, (3, 0), None, (2, 0)])
    (high,) = [s for s in swings(quiet, 2) if s.kind == "HIGH"]
    assert high.known_ms == end(6)  # two bars with trades


#        up to 10, back to 6, close above 10, back to 8, close below 8
TREND = [(5, 4), (10, 7), (8, 6), (9, 7, 9), (12, 9, 12), (11, 8, 9), (12, 9, 10), (9, 5, 5)]


def test_bos_with_the_trend_and_choch_against_it():
    bars = candles(TREND)
    found = breaks(bars, swings(bars, 1))
    assert [(b.kind, b.way, b.price, b.known_ms) for b in found] == [
        ("BOS", "UP", 10, end(4)),
        ("CHOCH", "DOWN", 8, end(7)),
    ]
    assert found[0].swing_ms == T0 + MINUTE and found[0].at_ms == T0 + 4 * MINUTE


def test_a_touch_is_no_break():
    bars = candles([(5, 4), (10, 7), (8, 6), (9, 7, 9), (12, 9, 10), (9, 7, 8)])
    assert breaks(bars, swings(bars, 1)) == []  # above 10 inside the bar, closed at 10


def test_a_divergence_candidate():
    bars = highs(5, 10, 6, 11, 7, cvd=[0, 8, 7, 6, 5])
    (found,) = [d for d in divergences(bars, swings(bars, 1)) if d.way == "DOWN"]
    assert (found.first.price, found.second.price, found.known_ms) == (10, 11, end(4))
    assert found.complete
    agrees = highs(5, 10, 6, 11, 7, cvd=[0, 8, 7, 9, 5])
    assert not [d for d in divergences(agrees, swings(agrees, 1)) if d.way == "DOWN"]
    lows = candles([(20, 9), (20, 5), (20, 8), (20, 4), (20, 6)], cvd=[0, -8, -7, -8, -5])
    (up,) = [d for d in divergences(lows, swings(lows, 1)) if d.way == "UP"]
    assert (up.first.price, up.second.price) == (5, 4)
    holed = candles([(v, 0) for v in (5, 10, 6, 11, 7)], cvd=[0, 8, 7, 6, 5], missing={2})
    assert not [d for d in divergences(holed, swings(holed, 1)) if d.way == "DOWN"][0].complete


def _absorb(high: int, after: int, volume=(100, 0)):
    """60 quiet bars, one with 100 bought at price 50, and the bar after it."""
    bars = candles([(50, 50)] * 60 + [(high, 50), (after, 50)])
    rows = [{50: (3, 2)}] * 60 + [{50: volume}, {50: (1, 1)}]
    return absorptions(bars, rows, 1, 20)


def test_an_absorption_candidate():
    (found,) = _absorb(50, 50)
    assert (found.side, found.row, found.qty, found.moved) == ("BUY", 50, 100, 0)
    assert (found.at_ms, found.known_ms) == (T0 + 60 * MINUTE, end(61))
    assert len(_absorb(50, 69)) == 1
    assert _absorb(70, 50) == [] and _absorb(50, 70) == []  # 20 ticks further
    assert _absorb(50, 50, volume=(3, 3)) == []  # not more than usual


def test_nothing_is_known_early():
    pick, price, rows, cvd = random.Random(4), 1000, [], []
    for _ in range(400):
        price += pick.randint(-12, 12)
        high, low = price + pick.randint(0, 9), price - pick.randint(0, 9)
        rows.append((high, low, pick.randint(low, high)) if pick.random() > 0.05 else None)
        cvd.append(pick.randint(-500, 500))
    bars = candles(rows, cvd=cvd, missing={50, 51, 200})
    levels = [{} if r is None else {r[1]: (pick.randint(1, 99), pick.randint(1, 99))} for r in rows]

    def everything(n: int) -> list:
        cut = bars[:n]
        known = swings(cut, 3)
        return [
            known,
            breaks(cut, known),
            divergences(cut, known),
            absorptions(cut, levels[:n], 1, 9),
        ]

    full = everything(400)
    assert all(len(part) > 5 for part in full[:3])
    for n in (90, 201, 333):
        now = bars[n - 1].end_ms
        for part, whole in zip(everything(n), full, strict=True):
            assert part == [x for x in whole if x.known_ms <= now]
        # A gap's state is the state of now; which gaps there are does not change.
        mine = [(g.way, g.low, g.high, g.known_ms) for g in gaps(bars[:n])]
        assert mine == [(g.way, g.low, g.high, g.known_ms) for g in gaps(bars) if g.known_ms <= now]
