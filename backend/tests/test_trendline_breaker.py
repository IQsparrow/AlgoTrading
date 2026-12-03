"""Trendline Breaker model (docs/29 section 14): the rules of docs/reference/trendline_breaker.pine.

The hand-made sequences use swing_length 1 so every expected event can be worked out by hand.
Each comment shows the working. Bars are (open, high, low, close), one minute apart."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.strategies.trendline_breaker import (
    Line,
    TlbBar,
    TlbParams,
    TrendlineBreaker,
    run,
)

D = Decimal
TICK = D("0.01")


def bars(rows, start=0, step=60):
    return [
        TlbBar(start + i * step, D(str(o)), D(str(h)), D(str(low)), D(str(c)))
        for i, (o, h, low, c) in enumerate(rows)
    ]


def summary(result):
    return [
        (e.index, e.kind, e.side, None if e.price is None else float(e.price))
        for e in result.events()
    ]


# Bars 0-5 build the resistance line; swing highs 110 (bar 1, t=60) and 108 (bar 3, t=180), the
# newer lower, so it is valid when the second is known at bar 4. Slope -2 / 120 s = -1 per bar:
# the line is 107 at bar 4 (t=240), 106 at bar 5, 105 at bar 6, 104 at bar 7, 103 at bar 8.
BASE = [
    (100, 101, 99, 100),  # 0
    (100, 110, 98, 105),  # 1  swing high 110
    (105, 106, 100, 102),  # 2
    (102, 108, 101, 104),  # 3  swing high 108
    (104, 107, 100, 101),  # 4  line armed: 107; close 101 is under it
    (101, 104, 100, 103),  # 5  line 106
    (103, 112, 102, 111),  # 6  line 105: close 111 above it: BREAK, stop = low 102 (< 105)
    (111, 113, 106, 108),  # 7  line 104: age 1, low 106 above the line: no retest yet
]
LONG = TlbParams(swing_length=1, direction="long")


def test_break_and_retest_make_an_entry_at_the_line_and_the_target_is_reached_on_the_bar():
    rows = BASE + [(108, 109, 103, 107)]  # 8  line 103: low 103 <= 103 and close 107 > 103
    # entry 103, stop 102, risk 1, target 103 + 2 * 1 = 105, and the bar's high 109 reaches it
    out = run(bars(rows), TICK, LONG)
    assert summary(out) == [
        (6, "break", "long", 105.0),
        (8, "entry", "long", 103.0),
        (8, "tp", "long", 105.0),
    ]
    entry = out.events()[1]
    assert (entry.stop, entry.target) == (D("102"), D("105"))
    (trade,) = out.trades
    assert (trade.entry, trade.exit_price, trade.exit_reason, trade.result) == (
        D(103),
        D(105),
        "tp",
        D(2),
    )
    assert out.bars[6].resistance.state == "broken" and out.bars[6].resistance.stop == D(102)
    assert out.bars[8].resistance.state == "none"  # the line was used


def test_a_retest_bar_that_reaches_the_stop_is_rejected_and_the_line_is_dropped():
    rows = BASE + [
        (108, 109, 101, 107)
    ]  # 8: touches the line (low 101 <= 103) and low 101 <= stop 102
    out = run(bars(rows), TICK, LONG)
    assert summary(out) == [(6, "break", "long", 105.0), (8, "rejected", "long", 103.0)]
    assert out.events()[1].reason == "structure broken"
    assert out.trades == [] and out.bars[8].resistance.state == "none"


def test_a_retest_after_the_window_is_dropped_but_one_on_its_last_bar_is_taken():
    rows = BASE + [(108, 110, 106, 109), (109, 111, 107, 110)]  # 8 age 2, 9 age 3: no touch
    out = run(bars(rows), TICK, TlbParams(swing_length=1, direction="long", retest_bars=2))
    assert summary(out) == [(6, "break", "long", 105.0), (9, "dropped", "long", 102.0)]
    assert out.events()[1].reason == "the retest window passed"
    last = run(
        bars(BASE + [(108, 109, 103, 107)]),
        TICK,
        TlbParams(swing_length=1, direction="long", retest_bars=2),
    )
    assert (8, "entry", "long", 103.0) in summary(last)  # age 2 is still inside a window of 2


def test_a_break_whose_stop_is_not_under_the_line_drops_the_line_and_makes_no_break():
    rows = BASE[:6] + [(103, 112, 106, 111)]  # 6: close 111 > 105 but low 106 is not below 105
    out = run(bars(rows), TICK, LONG)
    assert summary(out) == [(6, "dropped", "long", 105.0)]
    assert out.events()[0].reason == "the break candle's stop is not beyond the line"


def test_the_stop_buffer_is_in_ticks_and_moves_the_stop():
    rows = BASE + [(108, 109, 103, 107)]
    out = run(
        bars(rows), D("0.5"), TlbParams(swing_length=1, direction="long", stop_buffer_ticks=2)
    )
    brk, entry, tp = out.events()
    assert brk.stop == D("101")  # low 102 - 2 ticks of 0.5
    assert (entry.stop, entry.target) == (D("101"), D("107"))  # risk 2, target 103 + 2 * 2
    assert tp.price == D("107")


def test_a_new_valid_pair_does_not_replace_a_line_while_a_trade_is_open_but_does_after():
    rows = BASE + [
        (108, 109, 103, 107),  # 8  entry 103, stop 102, target 103 + 20 = 123 (rr 20): stays open
        (107, 111, 104, 109),  # 9
        (109, 110, 105, 106),  # 10 swing high 111 (bar 9, t=540): pair 113 -> 111 is valid
        (106, 108, 100, 101),  # 11 low 100 <= stop 102: stopped out
        (101, 104, 99, 100),  # 12 the waiting pair replaces the line now
    ]
    out = run(bars(rows), TICK, TlbParams(swing_length=1, direction="long", risk_reward=D(20)))
    kinds = [(e.index, e.kind) for e in out.events()]
    assert kinds == [(6, "break"), (8, "entry"), (11, "sl")]
    assert out.bars[10].resistance.state == "none"  # a valid pair exists, but the trade is open
    assert out.bars[11].resistance.state == "none"
    new = out.bars[12].resistance
    assert new.state == "active" and (new.line.p1, new.line.p2) == (D(113), D(111))
    assert out.trades[0].exit_price == D(102) and out.trades[0].exit_reason == "sl"


def test_the_stop_is_checked_before_the_target_when_both_fall_in_one_bar():
    rows = BASE + [
        (
            104,
            104,
            103,
            104,
        ),  # 8  entry 103, stop 102, rr 1.5 target 104.5: high 104 does not reach it
        (103, 106, 101, 105),  # 9  low 101 <= 102 and high 106 >= 104.5: the stop comes first
    ]
    out = run(bars(rows), TICK, TlbParams(swing_length=1, direction="long", risk_reward=D("1.5")))
    assert [(e.index, e.kind, float(e.price)) for e in out.events()][-1] == (9, "sl", 102.0)
    assert out.trades[0].result == D(-1)


def test_a_time_exit_closes_at_the_open_of_that_bar():
    rows = BASE + [
        (108, 109, 103, 107),  # 8  entry (rr 20: target 123)
        (107, 110, 104, 106),  # 9  1 bar in the trade
        (106, 109, 105, 107),  # 10 2 bars in: close at this bar's open, 106
    ]
    out = run(
        bars(rows),
        TICK,
        TlbParams(swing_length=1, direction="long", risk_reward=D(20), max_bars_in_trade=2),
    )
    last = out.events()[-1]
    assert (last.index, last.kind, last.price) == (10, "time_exit", D(106))
    assert out.trades[0].result == D(3) and out.trades[0].exit_reason == "time_exit"


# ------------------------------------------------------------------ the mirror side


def test_a_support_line_breaks_down_and_a_short_enters_on_the_retest():
    # The BASE sequence turned upside down around 200: lows become highs. Support joins two rising
    # swing lows, the newer higher; a close under it breaks, a high back to it retests.
    mirrored = [
        (200 - o, 200 - low, 200 - h, 200 - c) for (o, h, low, c) in BASE + [(108, 109, 103, 107)]
    ]
    out = run(bars(mirrored), TICK, TlbParams(swing_length=1, direction="short"))
    assert summary(out) == [
        (6, "break", "short", 95.0),
        (8, "entry", "short", 97.0),
        (8, "tp", "short", 95.0),
    ]
    entry = out.events()[1]
    assert (entry.stop, entry.target) == (D("98"), D("95"))
    assert out.trades[0].side == "short" and out.trades[0].result == D(2)


def test_direction_long_only_ignores_the_support_side_and_the_reverse():
    mirrored = [
        (200 - o, 200 - low, 200 - h, 200 - c) for (o, h, low, c) in BASE + [(108, 109, 103, 107)]
    ]
    assert run(bars(mirrored), TICK, LONG).events() == []
    assert (
        run(
            bars(BASE + [(108, 109, 103, 107)]), TICK, TlbParams(swing_length=1, direction="short")
        ).events()
        == []
    )


def _staged(close, open_):
    """A model with a broken resistance (100, stop 95) and a broken support (102, stop 107), both
    waiting for a retest, then one bar that qualifies for both."""
    model = TrendlineBreaker(D(1), TlbParams(risk_reward=D(2)))
    model.step(TlbBar(0, D(100), D(100), D(100), D(100)))
    model.bars.pop()  # the staging bar is not part of the run
    model.res.line, model.res.on, model.res.broken = Line("long", 0, D(100), 60, D(100)), True, True
    model.res.stop, model.res.break_index = D(95), -5
    model.sup.line, model.sup.on, model.sup.broken = (
        Line("short", 0, D(102), 60, D(102)),
        True,
        True,
    )
    model.sup.stop, model.sup.break_index = D(107), -5
    model.result.bars.clear()
    return model.step(TlbBar(120, D(str(open_)), D(103), D(99), D(str(close))))


def test_when_both_sides_qualify_on_one_bar_a_bullish_close_takes_the_long():
    out = _staged(close="101", open_="100")  # close > open
    assert [(e.kind, e.side) for e in out.events] == [("entry", "long")]
    assert out.events[0].price == D(100) and out.events[0].target == D(110)


def test_when_both_sides_qualify_on_one_bar_a_bearish_close_takes_the_short():
    out = _staged(close="101", open_="101.5")  # close < open
    assert [(e.kind, e.side) for e in out.events] == [("entry", "short")]
    assert out.events[0].price == D(102) and out.events[0].target == D(92)


# ------------------------------------------------------------------ swings and lines


def test_a_swing_is_known_swing_length_bars_later_and_ties_count_on_both_sides():
    model = TrendlineBreaker(TICK, TlbParams(swing_length=2))
    highs = [1, 2, 5, 5, 3, 1, 1]  # the two 5s tie: each is the extreme of its window
    seen = []
    for i, h in enumerate(highs):
        model.step(TlbBar(i * 60, D(h), D(h), D(h) - D("0.5") - i * D("0.01"), D(h)))
        seen.append(model.res.gen)
    # bar 2 (the first 5) is known at bar 4, bar 3 (the second 5) at bar 5
    assert seen == [0, 0, 0, 0, 1, 2, 2]
    assert model.res.t2 == 3 * 60 and model.res.p2 == D(5)


def test_a_resistance_pair_must_fall_and_a_support_pair_must_rise():
    up = bars([(1, 2, 1, 1), (1, 6, 1, 2), (2, 3, 1, 2), (2, 9, 1, 3), (3, 4, 1, 2), (2, 3, 1, 2)])
    out = run(up, TICK, TlbParams(swing_length=1))  # highs 6 then 9: rising, so no resistance
    assert all(b.resistance.state == "none" for b in out.bars)
    down = bars(
        [(1, 2, 1, 1), (1, 9, 1, 2), (2, 3, 1, 2), (2, 6, 1, 3), (3, 4, 1, 2), (2, 3, 1, 2)]
    )
    assert run(down, TICK, TlbParams(swing_length=1)).bars[-1].resistance.state in (
        "active",
        "broken",
    )


def test_the_line_runs_on_time_not_on_bar_count_so_it_continues_across_a_weekend_gap():
    line = Line("long", 0, D(110), 3600, D(108))  # falls 2 an hour
    weekend = 3600 + 2 * 86400 + 3600  # two days and an hour after the second point
    assert line.price_at(weekend) == D(108) - D(2) * D(weekend - 3600) / D(3600)
    assert line.price_at(7200) == D(106)
    # the same two points drawn through the model with a gap of two days between two bars
    rows = BASE[:5]
    times = [0, 60, 120, 180, 240]
    model = TrendlineBreaker(TICK, TlbParams(swing_length=1, direction="long"))
    for (o, h, low, c), t in zip(rows, times, strict=True):
        model.step(TlbBar(t, D(o), D(h), D(low), D(c)))
    later = 240 + 2 * 86400
    expected = D(108) + D(-2) * D(later - 180) / D(120)
    model.step(TlbBar(later, D(100), D(101), D(99), D(100)))
    assert model.res.line.price_at(later) == expected
    # the bar closes far above the falling line, and the event carries the time-based price;
    # counting bars (108 - 1) would have given a very different number
    assert model.result.bars[-1].events[0].price == expected


def test_bars_must_ascend_and_parameters_are_checked():
    model = TrendlineBreaker(TICK)
    model.step(TlbBar(60, D(1), D(1), D(1), D(1)))
    with pytest.raises(ValueError, match="ascending"):
        model.step(TlbBar(60, D(1), D(1), D(1), D(1)))
    for bad in (
        TlbParams(swing_length=0),
        TlbParams(retest_bars=0),
        TlbParams(swing_length=1, direction="sideways"),
        TlbParams(risk_reward=D(0)),
        TlbParams(stop_buffer_ticks=-1),
        TlbParams(max_bars_in_trade=-1),
    ):
        with pytest.raises(ValueError):
            TrendlineBreaker(TICK, bad)
    with pytest.raises(ValueError):
        TrendlineBreaker(D(0))


def test_the_same_bars_and_parameters_give_the_same_output_and_hash():
    rows = BASE + [(108, 109, 103, 107)]
    first = run(bars(rows), TICK, LONG)
    again = run(bars(rows), TICK, LONG)
    assert first.events() == again.events() and first.digest() == again.digest()
    assert (
        run(
            bars(rows), TICK, TlbParams(swing_length=1, direction="long", risk_reward=D(3))
        ).digest()
        != first.digest()
    )
    assert run(bars(rows[:-1]), TICK, LONG).digest() != first.digest()


def test_no_look_ahead_a_run_stopped_at_a_bar_matches_the_same_prefix_of_a_longer_run():
    rows = BASE + [(108, 109, 103, 107), (107, 111, 104, 109), (109, 110, 105, 106)]
    full = run(bars(rows), TICK, TlbParams(swing_length=1, direction="long", risk_reward=D(20)))
    for stop_at in range(len(rows)):
        part = run(
            bars(rows[: stop_at + 1]),
            TICK,
            TlbParams(swing_length=1, direction="long", risk_reward=D(20)),
        )
        assert part.bars[-1].events == full.bars[stop_at].events
        assert part.bars[-1].resistance.state == full.bars[stop_at].resistance.state
        assert part.bars[-1].resistance.price == full.bars[stop_at].resistance.price
