"""The collector: reconnects, feed health, depth plans, following the strike at the money, and
the same code on every shape of feed a paid provider may have."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.india_orderflow.collector import BACKOFF_SECONDS, Collector, Follow, State
from app.india_orderflow.events import Contract, FeedStatus, Quality
from app.india_orderflow.instruments import Listing, Watch
from app.india_orderflow.providers.base import (
    FeedError,
    PlanEnded,
    RateLimited,
    TokenEnded,
    plan_depth,
)
from app.india_orderflow.validation import ENOUGH_STEPS, FeedCheck
from tests.india_feed_kit import (
    BANK_FUT,
    DEEP_200,
    FREE_5,
    MIXED_30,
    NIFTY,
    NIFTY_CE,
    NIFTY_FUT,
    SHAPES,
    SPLIT_SIDES,
    T0,
    TRADES_NO_SIDE,
    TRADES_WITH_SIDE,
    SimulatedProvider,
    assert_provider_conforms,
    change,
    picture,
    tick,
    trade,
)

WANTED = [(NIFTY_FUT, "K1"), (BANK_FUT, "K2")]


class Clock:
    """Our clock. Sleeping moves it on; after `naps` sleeps the run is cancelled."""

    def __init__(self, naps: int = 0) -> None:
        self.ms = T0
        self.naps = naps
        self.slept: list[float] = []

    def __call__(self) -> int:
        return self.ms

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.ms += int(seconds * 1000)
        if len(self.slept) >= self.naps:
            raise asyncio.CancelledError


def build(provider: SimulatedProvider, clock: Clock, **more: Any) -> Collector:
    more.setdefault("market_open", lambda _: True)
    return Collector(provider, now_ms=clock, sleep=clock.sleep, **more)


async def play(collector: Collector) -> None:
    with pytest.raises(asyncio.CancelledError):
        await collector.run()


def quality(collector: Collector, contract: Contract, now: int) -> tuple[Quality, str]:
    return collector.quality_of(collector.lines[contract.id], now)


@pytest.mark.parametrize("shape", SHAPES, ids=lambda shape: shape.provider)
def test_every_simulated_feed_clears_the_shared_bar(shape):
    assert_provider_conforms(SimulatedProvider(shape))


# ---------------------------------------------------------------------- connection


async def test_a_broken_connection_drops_every_book_and_the_next_one_rebuilds_them():
    seen: list[tuple[State, bool]] = []
    clock = Clock(naps=2)
    good = [picture(NIFTY_FUT, 1000, 1001, 5), picture(BANK_FUT, 2000, 2001, 5)]
    provider = SimulatedProvider(FREE_5, [*good, FeedError("line cut")], [good[0], FeedError("x")])
    collector = build(provider, clock)
    await collector.watch(WANTED)
    collector.listeners.append(
        lambda _: seen.append((collector.state, collector.lines[BANK_FUT.id].book.usable))
    )
    await play(collector)
    # On the second connection the Bank Nifty book is unknown until its own picture arrives.
    assert seen == [(State.LIVE, False), (State.LIVE, True), (State.LIVE, False)]
    assert provider.connections == 2 and collector.reconnects == 2
    assert collector.state is State.STOPPED and provider.closed
    first = collector.quality.latest(10)[-1]
    assert (first.kind, first.detail, first.state) == ("disconnect", "line cut", "repaired")


async def test_waits_grow_and_start_again_after_a_live_connection():
    fail = [FeedError("no answer")]
    live = [picture(NIFTY_FUT, 1000, 1001, 5), FeedError("cut")]
    clock = Clock(naps=11)
    collector = build(SimulatedProvider(FREE_5, *[fail] * 8, live, *[fail] * 2), clock)
    await collector.watch(WANTED)
    await play(collector)
    assert clock.slept == [1, 2, 4, 8, 16, 32, 60, 60, 1, 2, 4]
    assert BACKOFF_SECONDS[-1] == 60
    assert collector.reconnects == 1  # one live connection broke; failed tries are not counted


async def test_a_rate_limit_is_waited_out_as_told():
    clock = Clock(naps=2)
    provider = SimulatedProvider(FREE_5, [RateLimited("wait", 45.0)], [RateLimited("wait", 0.5)])
    await play(build(provider, clock))
    assert clock.slept == [45.0, 2.0]


@pytest.mark.parametrize(
    ("error", "state"),
    [(TokenEnded("token ended"), State.TOKEN_ENDED), (PlanEnded("plan ended"), State.PLAN_ENDED)],
)
async def test_an_ended_token_or_plan_stops_the_feed_and_nothing_is_guessed(error, state):
    clock = Clock()
    provider = SimulatedProvider(MIXED_30, [picture(NIFTY_FUT, 1000, 1001, 30), error])
    collector = build(provider, clock)
    await collector.watch(WANTED)
    await collector.run()  # returns by itself: a retry cannot help
    assert (collector.state, clock.slept, provider.closed) == (state, [], True)
    assert quality(collector, NIFTY_FUT, T0) == (Quality.UNKNOWN, str(error))
    assert collector.lines[NIFTY_FUT.id].book.figures() is None
    assert collector.view()["reason"] == str(error)


# ---------------------------------------------------------------------- feed health


async def test_the_label_of_each_contract_says_what_can_be_trusted():
    clock = Clock(naps=1)
    collector = build(SimulatedProvider(FREE_5), clock, stale_ms=5000)
    await collector.watch([*WANTED, (NIFTY, "I1")])
    collector.state = State.LIVE
    assert quality(collector, NIFTY_FUT, T0) == (Quality.UNKNOWN, "nothing received yet")
    collector.take(tick(NIFTY_FUT, 1000))
    assert quality(collector, NIFTY_FUT, T0) == (Quality.UNKNOWN, "no book received yet")
    collector.take(picture(NIFTY_FUT, 1000, 1001, 5))
    assert quality(collector, NIFTY_FUT, T0 + 5000) == (Quality.PROVIDER_AGGREGATED, "")
    assert quality(collector, NIFTY_FUT, T0 + 5001)[0] is Quality.STALE
    collector.take(picture(NIFTY_FUT, 1000, 1001, 3))
    assert quality(collector, NIFTY_FUT, T0)[0] is Quality.PARTIAL
    collector.take(picture(NIFTY_FUT, 1001, 1001, 5))  # locked: refused
    label, why = quality(collector, NIFTY_FUT, T0)
    assert label is Quality.UNKNOWN and "not below" in why
    assert collector.lines[NIFTY_FUT.id].invalid == 1
    # An index has no book, so its price alone is enough.
    collector.take(tick(NIFTY, 2_400_000))
    assert quality(collector, NIFTY, T0) == (Quality.PROVIDER_AGGREGATED, "")


async def test_outside_market_hours_the_feed_is_closed_and_not_stale():
    hours = {"open": True}
    collector = build(SimulatedProvider(FREE_5), Clock(), market_open=lambda _: hours["open"])
    await collector.watch(WANTED)
    collector.state = State.LIVE
    collector.take(picture(NIFTY_FUT, 1000, 1001, 5))
    hour = T0 + 3_600_000
    assert quality(collector, NIFTY_FUT, hour)[0] is Quality.STALE
    # The provider says the segment closed: a holiday that is not in the app's calendar.
    collector.take(FeedStatus("SIM", hour, {"NSE_FO": "NORMAL_CLOSE", "NSE_EQ": "NORMAL_OPEN"}))
    assert quality(collector, NIFTY_FUT, hour) == (Quality.UNKNOWN, "market closed")
    collector.take(FeedStatus("SIM", hour, {"NSE_FO": "NORMAL_OPEN"}))
    assert quality(collector, NIFTY_FUT, hour)[0] is Quality.STALE
    hours["open"] = False
    assert quality(collector, NIFTY_FUT, hour) == (Quality.UNKNOWN, "market closed")


async def test_the_default_clock_uses_indian_market_hours():
    collector = Collector(SimulatedProvider(FREE_5), now_ms=lambda: T0)
    await collector.watch(WANTED)
    assert collector.is_open(NIFTY_FUT, T0)  # Tuesday 09:45 IST
    assert not collector.is_open(NIFTY_FUT, T0 - 3_600_000)  # 08:45 IST
    assert not collector.is_open(NIFTY_FUT, T0 - 2 * 86_400_000)  # Sunday


async def test_the_health_view_is_plain_data_with_rates_and_delays():
    collector = build(SimulatedProvider(FREE_5), Clock())
    await collector.watch(WANTED)
    collector.state = State.LIVE
    for second in range(90):  # one update a second for a minute and a half
        at = T0 + second * 1000
        sent = picture(NIFTY_FUT, 240_005, 240_006, 5, at=at)
        collector.take(type(sent)(**{**sent.__dict__, "exchange_ms": at - 40}))
    end = T0 + 89_000
    collector.take(
        tick(NIFTY_FUT, 240_005, at=end, last_qty=75, day_volume=1500, open_interest=90_000)
    )
    view = json.loads(json.dumps(collector.view(end)))
    line = view["instruments"][0]
    assert (line["id"], line["provider_key"], line["expiry"]) == (NIFTY_FUT.id, "K1", "2026-12-29")
    assert line["updates_last_minute"] == 61  # sixty books and one price
    assert (line["books"], line["ticks"], line["delay_ms"]) == (90, 1, 40)
    assert (line["last_price"], line["day_volume"]) == ("24000.5", 1500)
    assert (line["quality"], line["bid_levels"], line["depth_levels"]) == (
        "PROVIDER_AGGREGATED",
        5,
        5,
    )
    assert view["max_delay_ms"] == 40 and view["provider"]["provider"] == "SIM_FREE_5"
    idle = json.loads(json.dumps(collector.view(end + 120_000)))["instruments"]
    assert idle[0]["updates_last_minute"] == 0 and idle[0]["quality"] == "STALE"
    assert (idle[1]["last_price"], idle[1]["quality"]) == (None, "UNKNOWN")


async def test_events_for_a_contract_nobody_asked_for_are_left_alone():
    collector = build(SimulatedProvider(FREE_5), Clock())
    await collector.watch(WANTED[:1])
    heard: list[Any] = []
    collector.listeners.append(heard.append)
    collector.take(tick(BANK_FUT, 1))
    assert heard == [] and list(collector.lines) == [NIFTY_FUT.id]


# ---------------------------------------------------------------------- depth plans


def test_the_deepest_book_goes_to_the_top_of_the_list_within_every_limit():
    names = [f"C{n}" for n in range(6)]
    plan, over = plan_depth(MIXED_30, names)
    assert [plan[name].name for name in names] == ["d30", "d30", "d5", "d5", "d5", "d5"]
    assert over == []
    plan, over = plan_depth(MIXED_30, [f"C{n}" for n in range(103)])
    assert (len(plan), over) == (100, ["C100", "C101", "C102"])  # 100 over both modes together
    assert plan_depth(FREE_5, ["A", "A", "B"])[0].keys() == {"A", "B"}


async def test_the_list_is_capped_and_a_changed_depth_starts_a_new_book():
    provider = SimulatedProvider(MIXED_30)
    collector = build(provider, Clock(), max_instruments=3)
    await collector.watch([(NIFTY_FUT, "K1"), (BANK_FUT, "K2")])
    collector.state = State.LIVE
    collector.take(picture(NIFTY_FUT, 1000, 1001, 30))
    collector.take(picture(BANK_FUT, 2000, 2001, 30))
    # The option and the index move to the top: Nifty keeps 5 levels, Bank Nifty no longer fits.
    await collector.watch([(NIFTY_CE, "K3"), (NIFTY, "I1")])
    modes = {line.contract.id: line.mode.levels for line in collector.lines.values()}
    assert modes == {NIFTY_CE.id: 30, NIFTY.id: 30, NIFTY_FUT.id: 5}
    assert collector.left_out == [BANK_FUT.id]
    assert not collector.lines[NIFTY_FUT.id].book.usable  # thirty old levels are not five new ones
    assert provider.subscription_calls[-1] == [NIFTY_CE.id, NIFTY.id, NIFTY_FUT.id]


async def test_a_contract_that_keeps_its_depth_keeps_its_book():
    collector = build(SimulatedProvider(FREE_5), Clock())
    await collector.watch(WANTED[:1])
    collector.state = State.LIVE
    collector.take(picture(NIFTY_FUT, 1000, 1001, 5))
    await collector.watch(WANTED)
    assert collector.lines[NIFTY_FUT.id].book.usable


# ---------------------------------------------------------------------- the strike at the money


def listing() -> Listing:
    week = date(2026, 12, 29)
    chain = [
        Contract("NSE", "FO", "NIFTY", kind, Decimal("0.05"), 75, week, Decimal(strike))
        for strike in (23950, 24000, 24050)
        for kind in ("CE", "PE")
    ]
    contracts = {c.id: c for c in [NIFTY, NIFTY_FUT, *chain]}
    return Listing("sim", contracts, {cid: f"key-{cid}" for cid in contracts})


def option(strike: int, kind: str) -> str:
    return f"NSE_FO:NIFTY:2026-12-29:{strike}:{kind}"


async def test_options_join_when_the_spot_is_known_and_a_move_only_adds():
    clock = Clock(naps=1)
    script: Sequence[Any] = [
        tick(NIFTY, 2_401_000),  # 24010.00
        tick(NIFTY, 2_402_000),  # still nearest to 24000
        tick(NIFTY, 2_403_000),  # 24030.00: now nearest to 24050
        FeedError("end"),
    ]
    provider = SimulatedProvider(FREE_5, script)
    follow = Follow(listing(), [Watch("NIFTY", strikes_around=0)], lambda: date(2026, 12, 29))
    await play(build(provider, clock, follow=follow))
    start = [NIFTY.id, NIFTY_FUT.id]
    first = [*start, option(24000, "CE"), option(24000, "PE")]
    second = [*start, option(24050, "CE"), option(24050, "PE"), *first[2:]]
    assert provider.subscription_calls == [start, first, second]
    assert provider.wanted[0].key == f"key-{NIFTY.id}"


# ---------------------------------------------------------------------- shapes of paid feeds


async def test_a_deep_feed_with_sequence_numbers_is_verified_until_one_is_missing():
    clock = Clock(naps=1)
    labels: list[Quality] = []
    provider = SimulatedProvider(
        DEEP_200,
        [
            picture(NIFTY_FUT, 5000, 5001, 200, sequence=1),
            change(NIFTY_FUT, 2, 1, bids=[(5000, 9)]),
            change(NIFTY_FUT, 4, 3, bids=[(5000, 8)]),  # 3 was lost
            change(NIFTY_FUT, 5, 4, bids=[(5000, 7)]),
            picture(NIFTY_FUT, 5000, 5001, 200, sequence=6),
            FeedError("end"),
        ],
    )
    collector = build(provider, clock)
    await collector.watch(WANTED)
    collector.listeners.append(lambda _: labels.append(quality(collector, NIFTY_FUT, T0)[0]))
    await play(collector)
    good, gap = Quality.VERIFIED, Quality.GAP_DETECTED
    assert labels == [good, good, gap, gap, good]
    fault = next(f for f in collector.quality.latest(10) if f.kind.startswith("book"))
    assert (fault.state, fault.repeats) == ("repaired", 1)
    assert collector.lines[NIFTY_FUT.id].invalid == 2


async def test_sides_sent_apart_give_a_book_only_when_both_are_there():
    collector = build(SimulatedProvider(SPLIT_SIDES), Clock())
    await collector.watch(WANTED)
    collector.state = State.LIVE
    collector.take(picture(NIFTY_FUT, 1000, 1001, 20, side="BID"))
    assert quality(collector, NIFTY_FUT, T0) == (Quality.UNKNOWN, "only one side has arrived")
    collector.take(picture(NIFTY_FUT, 1000, 1001, 20, side="ASK", at=T0 + 100))
    assert quality(collector, NIFTY_FUT, T0 + 100) == (Quality.PROVIDER_AGGREGATED, "")


async def test_real_trades_are_counted_and_only_a_stated_side_makes_flow_verified():
    for shape, side, state in (
        (TRADES_WITH_SIDE, "BUY", "VERIFIED_SUPPORTED"),
        (TRADES_NO_SIDE, None, "ESTIMATED_ONLY"),
        (FREE_5, None, "NOT_YET_TESTED"),
    ):
        collector = build(SimulatedProvider(shape), Clock())
        await collector.watch(WANTED)
        if shape is not FREE_5:
            collector.take(trade(NIFTY_FUT, 1, 1000, 75, side))
        line = collector.lines[NIFTY_FUT.id]
        assert line.trades == (shape is not FREE_5)
        assert line.trades_with_side == (side is not None)
        assert collector.view()["provider"]["flow_state"] == state


# ---------------------------------------------------------------------- the feed check


def counted(steps: list[tuple[int | None, int]]) -> FeedCheck:
    """Steps of (last quantity, how much the day volume grew)."""
    check, volume = FeedCheck(), 1000
    check.tick(tick(NIFTY_FUT, 1, day_volume=volume, last_qty=75))
    for number, (qty, growth) in enumerate(steps, 1):
        volume += growth
        check.tick(tick(NIFTY_FUT, 1, at=T0 + number, day_volume=volume, last_qty=qty))
    return check


def test_the_feed_check_counts_what_each_volume_step_held():
    check = counted([(75, 75), (75, 0), (75, 300), (75, 25), (None, 75)])
    report = check.report()
    assert (report["volume_steps"], report["single"], report["joined"]) == (4, 1, 1)
    assert (report["odd"], report["no_last_qty"], report["trade_times"]) == (1, 1, 5)
    check.book(picture(NIFTY_FUT, 1000, 1001, 5))
    check.book(picture(NIFTY_FUT, 1000, 1001, 3))
    assert check.report()["levels"] == {"3": 1, "5": 1}


def test_the_feed_check_says_nothing_early_and_never_calls_the_flow_verified():
    assert counted([(75, 75)] * (ENOUGH_STEPS - 1)).every_trade == "NOT_YET_TESTED"
    assert counted([(75, 75)] * ENOUGH_STEPS).every_trade == "ESTIMATED_ONLY"
    mostly = [(75, 75)] * 475
    assert counted([*mostly, *[(75, 150)] * 25]).every_trade == "ESTIMATED_ONLY"  # exactly 5%
    assert counted([*mostly, *[(75, 150)] * 26]).every_trade == "NOT_SUPPORTED"
