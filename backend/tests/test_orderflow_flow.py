"""Delta, CVD and large trades with known answers (docs/orderflow/TEST_PLAN.md, OF-301 to 303)."""

from __future__ import annotations

import random

import pytest

from app.orderflow.flow import DAY, HOUR, INTERVALS, MINUTE, SECOND, TradeFlow
from app.orderflow.types import TradePrint


def trade(trade_id: int, side: str, qty: int, at: int = 0, price: int = 100) -> TradePrint:
    return TradePrint(trade_id, price, qty, qty, side, at, at, "aggTrade")  # type: ignore[arg-type]


def fill(*trades: TradePrint, **options) -> TradeFlow:
    flow = TradeFlow(**options)
    for one in trades:
        flow.add(one)
    return flow


def signed(number: int, delta: int, at: int) -> TradePrint:
    return trade(number, "BUY" if delta > 0 else "SELL", abs(delta), at)


def test_delta_and_cvd_by_minute():
    flow = fill(
        trade(1, "BUY", 500, 10),
        trade(2, "SELL", 200, 20),
        trade(3, "SELL", 700, MINUTE + 5),
        trade(4, "BUY", 100, 2 * MINUTE),
    )
    rows = flow.series(MINUTE, 10, 2 * MINUTE)
    assert [(r.bar.buy, r.bar.sell, r.bar.delta, r.cvd) for r in rows] == [
        (500, 200, 300, 300),
        (0, 700, -700, -400),
        (100, 0, 100, -300),
    ]
    assert flow.cvd == -300 and flow.complete


def test_open_high_low_close_follow_the_trade_numbers():
    flow = fill(
        trade(1, "BUY", 1, 0, 100),
        trade(2, "BUY", 1, 1, 107),
        trade(4, "SELL", 1, 3, 101),
        trade(3, "SELL", 1, 2, 95),  # late: it is the low, not the close
    )
    (row,) = flow.series(MINUTE, 5, 10)
    assert (row.bar.open, row.bar.high, row.bar.low, row.bar.close) == (100, 107, 95, 101)


def test_quiet_bars_are_there_with_zero_volume():
    flow = fill(trade(1, "BUY", 5, 0), trade(2, "BUY", 1, 3 * MINUTE))
    rows = flow.series(MINUTE, 10, 5 * MINUTE)
    assert [r.bar.volume for r in rows] == [5, 0, 0, 1, 0, 0]
    assert rows[1].bar.close is None and rows[1].cvd == 5
    assert [r.forming for r in rows] == [False] * 5 + [True]
    assert len(flow.series(MINUTE, 2, 5 * MINUTE)) == 2
    assert TradeFlow().series(MINUTE, 5, 0) == []


@pytest.mark.parametrize("reset", ["session", "rolling", "start"])
def test_long_bars_equal_the_short_bars_inside_them(reset):
    rng = random.Random(1)
    flow, at = TradeFlow(), DAY - 40 * MINUTE  # across midnight UTC
    for number in range(1, 4000):
        at += rng.randint(0, 2_000)
        flow.add(trade(number, rng.choice(("BUY", "SELL")), rng.randint(1, 99), at))
    short = {r.bar.start_ms: r for r in flow.series(SECOND, 21_600, at, reset, HOUR)}
    assert sum(r.bar.delta for r in short.values()) == flow.cvd
    for length in INTERVALS.values():
        for row in flow.series(length, 21_600, at, reset, HOUR):
            start = row.bar.start_ms
            inside = [short[s] for s in range(start, start + length, SECOND) if s in short]
            assert row.bar.buy == sum(r.bar.buy for r in inside)
            assert row.bar.sell == sum(r.bar.sell for r in inside)
            traded = [r.bar for r in inside if r.bar.trades]
            if traded:
                assert (row.bar.open, row.bar.close) == (traded[0].open, traded[-1].close)
            if start + length in short:  # the CVD at the end of a bar is the same in every length
                assert row.cvd == inside[-1].cvd


def test_session_cvd_starts_again_at_midnight_utc():
    flow = fill(signed(1, 5, DAY - MINUTE), signed(2, -2, DAY))
    rows = flow.series(MINUTE, 5, DAY, "session")
    assert [r.cvd for r in rows] == [5, -2]
    # The first day began before the feed did; the second is whole.
    assert [r.cvd_complete for r in rows] == [False, True]


def test_rolling_cvd_covers_the_last_minutes():
    flow = fill(*(signed(i + 1, d, i * MINUTE) for i, d in enumerate((1, 2, 4))))
    rows = flow.series(MINUTE, 5, 2 * MINUTE, "rolling", 2 * MINUTE)
    assert [r.cvd for r in rows] == [1, 3, 6]
    assert [r.cvd_complete for r in rows] == [False, True, True]


def test_rolling_cvd_over_seconds():
    flow = fill(*(signed(i + 1, 1, i * SECOND) for i in range(90)))
    rows = flow.series(SECOND, 200, 89 * SECOND, "rolling", MINUTE)
    assert rows[10].cvd == 11 and rows[-1].cvd == 60


def test_a_duplicate_is_counted_once():
    flow = TradeFlow()
    assert flow.add(trade(7, "BUY", 5)) and not flow.add(trade(7, "BUY", 5))
    assert flow.cvd == 5 and flow.duplicates == 1


def test_missing_trades_mark_the_bars_they_may_belong_to():
    flow = fill(
        trade(1, "BUY", 5, 0),
        trade(2, "BUY", 5, MINUTE),
        trade(6, "BUY", 5, 3 * MINUTE + 1),  # 3, 4 and 5 fell somewhere in minutes 1 to 3
        trade(7, "BUY", 5, 4 * MINUTE),
    )
    assert flow.missing == 3 and not flow.complete
    rows = flow.series(MINUTE, 9, 4 * MINUTE)
    assert [r.complete for r in rows] == [True, False, False, False, True]
    assert [r.cvd_complete for r in rows] == [True, False, False, False, False]
    rolling = flow.series(MINUTE, 9, 4 * MINUTE, "rolling", MINUTE)
    assert rolling[-1].cvd_complete  # its window lies after the hole


def test_a_late_trade_lands_in_its_own_minute_and_fills_the_hole():
    flow = fill(trade(1, "BUY", 5, 0), trade(3, "BUY", 5, MINUTE))
    assert flow.missing == 1 and not flow.complete
    late = trade(2, "SELL", 4, 10)
    assert flow.add(late) and not flow.add(late)
    assert flow.missing == 0 and flow.complete and (flow.late, flow.duplicates) == (1, 1)
    assert flow.series(MINUTE, 5, MINUTE)[0].bar.delta == 1


def test_an_outage_is_judged_by_the_next_trade_number():
    flow = fill(trade(1, "BUY", 1, 0))
    flow.interrupted()
    flow.interrupted()  # the reconnect failed too: still one outage
    assert not flow.complete  # unknown until a trade arrives
    rows = flow.series(MINUTE, 5, 2 * MINUTE)
    assert [r.complete for r in rows] == [False] * 3  # no trades seen is not the same as none made
    flow.add(trade(2, "BUY", 1, 3 * MINUTE))
    assert flow.complete and flow.interruptions == 1  # numbers go on: nothing was missed
    flow.interrupted()
    flow.add(trade(903, "BUY", 1, 4 * MINUTE))
    assert flow.missing == 900 and not flow.complete


def test_nothing_is_lost_before_the_first_trade():
    flow = TradeFlow()
    flow.interrupted()
    assert flow.complete and flow.interruptions == 0


def test_a_bar_the_feed_joined_half_way_is_not_complete():
    flow = fill(trade(1, "BUY", 5, 30_000), trade(2, "BUY", 5, MINUTE))
    assert [r.complete for r in flow.series(MINUTE, 5, MINUTE)] == [False, True]


def test_dropping_old_bars_keeps_the_running_total_right():
    flow = fill(
        *(trade(i + 1, "BUY", 10, i * MINUTE) for i in range(6)), keep_minutes_ms=2 * MINUTE
    )
    rows = flow.series(MINUTE, 99, 5 * MINUTE)
    assert [r.cvd for r in rows] == [40, 50, 60] and flow.cvd == 60
    assert flow.series(MINUTE, 99, 5 * MINUTE, "session")[-1].cvd == 60


def test_a_large_trade_exceeds_the_99th_percentile_of_the_trades_before_it():
    flow = fill(*(trade(i, "BUY", 1) for i in range(1, 100)), trade(100, "SELL", 50))
    (large,) = flow.large
    assert (large.trade.trade_id, large.threshold) == (100, 1)


def test_a_first_big_trade_is_not_judged_without_a_sample():
    assert not fill(trade(1, "BUY", 10_000), trade(2, "BUY", 20_000)).large


def test_large_trades_do_not_depend_on_later_ones():
    rng = random.Random(2)
    trades = [trade(i, "BUY", rng.randint(1, 1000), i) for i in range(1, 6000)]
    whole = fill(*trades)
    part = fill(*trades[:3000])
    assert [x for x in whole.large if x.trade.trade_id <= 3000] == list(part.large)
    assert 20 < len(whole.large) < 120  # about one in a hundred
    assert len(whole._sorted_sizes) == 2_000 == len(whole._sizes)
    assert whole._sorted_sizes == sorted(whole._sizes)
