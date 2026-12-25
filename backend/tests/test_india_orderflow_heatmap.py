"""The Indian heatmap: each second equals the book at its end, what is unknown, what is old, what a
browser is sent, and who may see it (IOF-015)."""

from __future__ import annotations

import base64
from typing import Any

import numpy as np
import pytest

from app.api import orderflow_ws
from app.india_orderflow import service as module
from app.india_orderflow.collector import Collector, State
from app.india_orderflow.events import BookLevel, BookPicture, FeedStatus
from app.india_orderflow.heatmap import keep_minutes
from app.india_orderflow.providers.base import Capabilities, FeedError, TokenEnded
from app.india_orderflow.service import IndiaFlowService
from app.india_orderflow.stream import HeatmapRequest, HeatmapStream
from app.orderflow.stream import PART_COLUMNS
from tests.india_feed_kit import (
    DEEP_200,
    FREE_5,
    NIFTY,
    NIFTY_FUT,
    T0,
    SimulatedProvider,
    change,
    picture,
    tick,
)
from tests.test_india_orderflow_dom import Clock, auth, closed_with, person

URL = "/api/v1/india-orderflow/ws"
FUT = NIFTY_FUT.id
S = 1000


async def feed(caps: Capabilities = FREE_5, clock: Clock | None = None, **more: Any) -> Collector:
    clock = clock or Clock()
    collector = Collector(SimulatedProvider(caps), now_ms=lambda: clock.now, **more)
    await collector.watch([(NIFTY_FUT, "k"), (NIFTY, "i")])
    collector.state = State.LIVE
    return collector


def seconds(collector: Collector, now: int) -> list[tuple[int, int, list[int], bool]]:
    """Second, first price, quantities and whether it is old, of every column up to now."""
    line = collector.lines[FUT]
    collector.settle(line, now)
    return [
        (
            (s.column.start_ms - T0) // S,
            s.column.sample.low,
            s.column.sample.cells.tolist(),
            s.stale,
        )
        for s in line.heat.seconds
    ]


def book(at: int, bids: dict[int, int], asks: dict[int, int]) -> BookPicture:
    return BookPicture(
        "SIM",
        FUT,
        at,
        tuple(BookLevel(p, q) for p, q in bids.items()),
        tuple(BookLevel(p, q) for p, q in asks.items()),
        5,
        exchange_ms=at,
    )


# ---------------------------------------------------------------------- the columns


async def test_a_second_is_the_book_at_its_end_over_the_prices_the_feed_covered():
    collector = await feed()
    collector.take(book(T0 + 100, {100: 65, 98: 130}, {101: 195, 104: 260}))
    collector.take(book(T0 + 900, {100: 70, 98: 130}, {101: 195, 104: 260}))
    collector.take(book(T0 + 1500, {99: 65}, {100: 130}))
    assert seconds(collector, T0 + 2 * S - 1) == [
        (0, 98, [130, 0, 70, 195, 0, 0, 260], False)  # 98 to 104: holes are empty, not unknown
    ]
    assert seconds(collector, T0 + 2 * S)[1] == (1, 99, [65, 130], False)


async def test_a_quiet_contract_keeps_its_book_and_is_marked_old_after_five_seconds():
    collector = await feed()
    collector.take(book(T0 + 500, {100: 65}, {101: 65}))
    found = seconds(collector, T0 + 8 * S)
    assert [s[0] for s in found] == list(range(8))
    assert [s[3] for s in found] == [False] * 5 + [True] * 3  # 5.5 s of silence at the end of 5
    collector.take(tick(NIFTY_FUT, 101, at=T0 + 8 * S + 1))  # any message ends the silence
    assert seconds(collector, T0 + 9 * S)[-1][3] is False


async def test_the_last_price_belongs_to_its_own_second():
    collector = await feed()
    collector.take(book(T0, {100: 65}, {101: 65}))
    collector.take(tick(NIFTY_FUT, 101, at=T0 + 1200))
    collector.take(tick(NIFTY_FUT, 100, at=T0 + 2100))
    seconds(collector, T0 + 3 * S)
    assert [s.last for s in collector.lines[FUT].heat.seconds] == [None, 101, 100]


async def test_no_column_while_a_side_is_empty_the_book_is_refused_or_the_feed_is_broken():
    clock = Clock()
    collector = await feed(clock=clock)
    collector.take(book(T0 + 10, {100: 65}, {101: 65}))
    collector.take(book(T0 + 1 * S, {}, {101: 65}))  # at its daily limit
    collector.take(book(T0 + 2 * S, {100: 65}, {101: 65}))
    collector.take(book(T0 + 3 * S, {102: 65}, {101: 65}))  # crossed
    collector.take(book(T0 + 4 * S, {100: 65}, {101: 65}))
    clock.now = T0 + 5 * S
    collector._broken("the feed failed", State.RECONNECTING)
    collector.take(book(T0 + 7 * S, {100: 65}, {101: 65}))
    assert [s[0] for s in seconds(collector, T0 + 8 * S)] == [0, 2, 4, 7]


async def test_a_missing_change_leaves_a_hole_until_a_new_picture():
    collector = await feed(DEEP_200)
    collector.take(picture(NIFTY_FUT, 1000, 1001, 3, sequence=1))
    collector.take(change(NIFTY_FUT, 2, 1, bids=[(1000, 7)], at=T0 + 500))
    collector.take(change(NIFTY_FUT, 4, 3, bids=[(1000, 9)], at=T0 + 1 * S))
    collector.take(picture(NIFTY_FUT, 1000, 1001, 3, sequence=9, at=T0 + 2 * S))
    found = seconds(collector, T0 + 3 * S)
    assert [s[0] for s in found] == [0, 2]
    assert found[0][2] == [102, 101, 7, 100, 101, 102]


async def test_a_closed_market_adds_nothing():
    closes = T0 + 2 * S
    collector = await feed(market_open=lambda at: at <= closes)
    collector.take(book(T0, {100: 65}, {101: 65}))
    assert [s[0] for s in seconds(collector, T0 + 5 * S)] == [0, 1]

    said = await feed()
    said.take(book(T0, {100: 65}, {101: 65}))
    said.take(FeedStatus("SIM", T0 + 2 * S, {"NSE_FO": "NORMAL_CLOSE"}))
    assert [s[0] for s in seconds(said, T0 + 5 * S)] == [0, 1]


@pytest.mark.parametrize(("caps", "minutes"), [(FREE_5, 60), (DEEP_200, 15)])
async def test_only_the_latest_minutes_are_kept(caps, minutes):
    collector = await feed(caps)
    assert collector.lines[FUT].heat.minutes == keep_minutes(caps.depth_levels) == minutes
    collector.take(picture(NIFTY_FUT, 1000, 1001, 3, sequence=1))
    found = seconds(collector, T0 + 2 * 3600 * S)
    assert (len(found), found[-1][0]) == (minutes * 60, 2 * 3600 - 1)
    assert found[0][0] == 2 * 3600 - minutes * 60


async def test_any_feed_equals_the_book_it_was_made_from():
    """Random books: each column against a plain reading of the last book of its second."""
    rng = np.random.default_rng(7)
    collector, want, at = await feed(), {}, T0
    for _ in range(400):
        at += int(rng.integers(50, 900))
        middle = int(rng.integers(500, 520))
        bids = {middle - int(d): int(rng.integers(1, 99)) for d in np.cumsum(rng.integers(1, 4, 5))}
        asks = {
            middle + int(d): int(rng.integers(1, 99)) for d in np.cumsum(rng.integers(0, 4, 5) + 1)
        }
        collector.take(book(at, bids, asks))
        want[(at - T0) // S] = (
            min(bids),
            [{**bids, **asks}.get(p, 0) for p in range(min(bids), max(asks) + 1)],
        )
    end = (at - T0) // S
    assert {s[0]: (s[1], s[2]) for s in seconds(collector, at)} == {
        k: v for k, v in want.items() if k < end
    }


# ---------------------------------------------------------------------- what a browser is sent


def cells(column: dict[str, Any]) -> list[int]:
    return np.frombuffer(base64.b64decode(column["cells"]), dtype="<u4").tolist()


async def test_the_past_comes_in_parts_then_each_second_once():
    clock = Clock()
    collector = await feed(clock=clock)
    collector.take(book(T0, {100: 65, 99: 130}, {101: 195, 102: 260}))
    collector.take(tick(NIFTY_FUT, 101, at=T0 + 1))
    clock.now = T0 + (PART_COLUMNS + 10) * S
    stream = HeatmapStream(HeatmapRequest(FUT, 1, 5), lambda: collector)
    first, second = stream.next(), stream.next()
    assert first is not None and second is not None
    assert (first["status"], first["best"]) == ("STALE", [100, 101])
    flags = [
        (m["data"]["first"], m["data"]["last"], len(m["data"]["columns"])) for m in (first, second)
    ]
    assert flags == [(True, False, PART_COLUMNS), (False, True, 10)]
    column = first["data"]["columns"][0]
    assert (column["t"], column["first"], column["bid"], column["ask"]) == (T0, 99, 100, 101)
    assert (cells(column), column["last"], column["stale"]) == ([130, 65, 195, 260], 101, False)
    assert second["data"]["columns"][-1]["stale"] is True
    assert stream.next() is None
    clock.now += S
    third = stream.next()
    assert third is not None and list(third["data"]) == ["columns"]
    assert [c["t"] for c in third["data"]["columns"]] == [T0 + (PART_COLUMNS + 10) * S]


async def test_a_price_row_only_partly_covered_is_left_out():
    clock = Clock()
    collector = await feed(clock=clock)
    collector.take(book(T0, {100: 65, 98: 130}, {101: 195, 106: 260}))
    clock.now = T0 + S
    sent = HeatmapStream(HeatmapRequest(FUT, 5, 5), lambda: collector).next()
    assert sent is not None
    column = sent["data"]["columns"][0]
    assert (column["first"], cells(column)) == (20, [260])  # 100 to 104 only


async def test_an_empty_heatmap_says_so_and_a_new_feed_begins_again():
    clock, running = Clock(), [await feed()]
    stream = HeatmapStream(HeatmapRequest(FUT), lambda: running[0])
    sent = stream.next()
    assert sent is not None and sent["data"] == {"first": True, "last": True}
    assert stream.next() is None
    running[0] = await feed(clock=clock)
    running[0].take(book(T0, {100: 65}, {101: 65}))
    clock.now = T0 + S
    again = stream.next()
    assert again is not None and again["data"]["first"] is True
    assert len(again["data"]["columns"]) == 1
    running[0] = None  # type: ignore[call-overload]
    stopped = stream.next()
    assert stopped is not None and (stopped["status"], stopped["data"]) == ("STOPPED", {})


# ---------------------------------------------------------------------- over the connection


SUBSCRIBE = {"type": "subscribe", "channel": "heatmap", "instrument_id": FUT}


@pytest.fixture
async def live(monkeypatch, session_factory, user) -> IndiaFlowService:
    clock = Clock()
    collector = await feed(clock=clock)
    collector.take(picture(NIFTY_FUT, 1000, 1001, 5))
    clock.now = T0 + 3 * S
    service = IndiaFlowService()
    service.collector, service.source, service.user_id = collector, "upstox", user.id
    monkeypatch.setattr(module, "_service", service)
    monkeypatch.setattr("app.db.base.SessionLocal", session_factory)
    orderflow_ws._open.clear()
    return service


def test_the_owner_gets_it_and_nobody_else(client, live, user, db):
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(user))
        socket.send_json({**SUBSCRIBE, "params": {"row": 2, "minutes": 60}})
        sent = socket.receive_json()
        assert (sent["channel"], sent["seq"], len(sent["data"]["columns"])) == ("heatmap", 1, 3)
    assert closed_with(client, auth(person(db, "member", "member")), SUBSCRIBE) == 4403
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(person(db, "second", "owner")))
        socket.send_json(SUBSCRIBE)
        assert socket.receive_json()["data"] == {}
    for wrong in ({"row": 3}, {"minutes": 7}):
        assert closed_with(client, auth(user), {**SUBSCRIBE, "params": wrong}) == 4400


async def test_the_feed_goes_on_after_a_break_with_the_past_kept():
    clock = Clock()

    async def nap(_: float) -> None:
        clock.now = T0 + 6 * S

    clock.now = T0 + 3 * S  # when the connection breaks
    quote = ({100: 65}, {101: 65})
    provider = SimulatedProvider(
        FREE_5,
        [book(T0, *quote), book(T0 + 2 * S, *quote), FeedError("lost")],
        [book(T0 + 6 * S, *quote), TokenEnded("over")],
    )
    collector = Collector(provider, now_ms=lambda: clock.now, sleep=nap)
    await collector.watch([(NIFTY_FUT, "k")])
    clock_end = T0 + 8 * S
    provider_events = collector.take

    def take(event) -> None:
        provider_events(event)
        if event.received_ms == T0 + 6 * S:
            clock.now = clock_end

    collector.take = take  # type: ignore[method-assign]
    await collector.run()
    kept = [(x.column.start_ms - T0) // S for x in collector.lines[FUT].heat.seconds]
    assert kept == [0, 1, 2, 6, 7]  # 3 to 5: the connection was away
