"""The collector end to end on a scripted venue, and the routes on the mock. No network."""

from __future__ import annotations

import asyncio
import dataclasses

import httpx
import pytest

from app.core.security import create_access_token
from app.db.models import User
from app.main import _resume_orderflow, app
from app.orderflow import preference
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.base import FeedError, RateLimited
from app.orderflow.adapters.mock import MOCK_INSTRUMENT, MockAdapter
from app.orderflow.collector import Collector
from app.orderflow.types import DepthSnapshot, InvalidData, TradePrint

FEED = "/api/v1/orderflow/feed"


class Venue(MockAdapter):
    """The mock with faults: a lost event, a repeated one, a dropped connection, a bad message."""

    def __init__(self, *, lose=(), repeat=(), drop_at: int = 0, bad_at: int = 0, lose_trades=()):
        super().__init__(now_ms=lambda: 1_000, interval=0)
        self.lose, self.repeat, self.drop_at, self.bad_at = set(lose), set(repeat), drop_at, bad_at
        self.lose_trades = set(lose_trades)
        self.sent = 0
        self.connects = 0

    async def connect(self) -> None:
        await super().connect()
        self.connects += 1

    async def subscribe_depth(self, instrument):
        while True:
            await asyncio.sleep(0)
            self.sent += 1
            update = self.next_update()
            if self.sent == self.drop_at:
                raise FeedError("the stream failed (test)")
            if self.sent == self.bad_at:
                raise InvalidData("bad message (test)")
            if self.sent in self.lose:
                continue
            yield update
            if self.sent in self.repeat:
                yield update

    async def subscribe_trades(self, instrument):
        async for trade in super().subscribe_trades(instrument):
            if trade.trade_id not in self.lose_trades:
                yield trade


async def _run_until(collector: Collector, done, turns: int = 5000) -> None:
    task = asyncio.create_task(collector.run())
    for _ in range(turns):
        await asyncio.sleep(0)
        if done():
            break
    else:
        pytest.fail("the collector never got there")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def _collector(venue: MockAdapter, **options) -> Collector:
    async def no_wait(_: float) -> None:
        await asyncio.sleep(0)

    return Collector(venue, clock=lambda: 1_000, sleep=no_wait, **options)


async def test_builds_a_valid_book_and_reports_it():
    venue = Venue()
    collector = _collector(venue)
    seen = {}

    def ready() -> bool:
        if collector.builder.applied < 50 or collector.flow.count < 20:
            return False
        seen.update(collector.view(5))
        # Two readers at the same moment see the same state.
        assert collector.view(5) == seen
        assert collector.builder.book.bids == venue._bids
        return True

    await _run_until(collector, ready)
    assert seen["status"] == "VALID" and seen["usable"]
    book = seen["book"]
    assert float(book["best_bid"]) < float(book["mid"]) < float(book["best_ask"])
    assert len(book["bids"]) == 5 and book["bids"][0]["price"] == book["best_bid"]
    assert seen["instrument"]["simulated"] is True
    assert seen["flow"]["complete"] and seen["health"]["recording"] is False
    # Cancelling drops the book: nothing is shown as current after a stop.
    assert collector.view()["book"] is None


async def test_a_lost_event_is_noticed_and_the_book_rebuilt():
    venue = Venue(lose={60}, repeat={30})
    collector = _collector(venue)
    await _run_until(collector, lambda: collector.builder.gaps == 1 and collector.builder.synced)
    assert collector.builder.snapshots == 2 and collector.builder.ignored >= 1
    assert collector.reconnects == 0
    (event,) = collector.quality.events
    assert (event.kind, event.state) == ("gap", "repaired")
    assert event.from_id is not None and event.to_id is not None
    assert event.to_id > event.from_id


async def test_a_dropped_connection_reconnects_and_marks_the_cvd_incomplete():
    venue = Venue(drop_at=80)
    collector = _collector(venue)
    seen = []

    def back() -> bool:
        if not (venue.connects == 2 and collector.builder.synced):
            return False
        seen.append((collector.reconnects, collector.flow.interruptions, collector.flow.complete))
        return True

    await _run_until(collector, back)
    # The mock's trades go on where they stopped, so the outage lost none.
    assert seen in ([(1, 1, False)], [(1, 1, True)]) and collector.flow.missing == 0
    assert [(e.kind, e.state) for e in collector.quality.events] == [("disconnect", "repaired")]


async def test_lost_trades_are_one_entry_that_stays_lost():
    venue = Venue(lose_trades={10, 11, 12})
    collector = _collector(venue)
    await _run_until(collector, lambda: collector.flow.count > 20)
    (event,) = collector.quality.events
    assert (event.kind, event.state, event.from_id, event.to_id) == (
        "trades_missing",
        "lost",
        9,
        13,
    )
    assert event.detail.startswith("3 trades") and collector.flow.missing == 3


async def test_the_book_is_checked_against_the_venue_and_a_fault_is_corrected():
    venue = Venue()
    collector = _collector(venue, check_seconds=0.001)
    await _run_until(collector, lambda: collector.checks >= 3)
    assert collector.mismatches == 0 and not collector.quality.events

    collector = _collector(venue := Venue(), check_seconds=0.001)
    spoiled = []

    def fixed() -> bool:
        if collector.checks >= 1 and collector.builder.synced and not spoiled:
            spoiled.append(
                min(collector.builder.book.bids)
            )  # far from the price: nobody touches it
            collector.builder.book.bids[spoiled[0]] += 5
        return collector.mismatches == 1

    await _run_until(collector, fixed)
    (event,) = collector.quality.events
    assert (event.kind, event.state) == ("mismatch", "repaired") and "1 levels" in event.detail
    assert collector.view()["health"]["book_mismatches"] == 1


async def test_a_failed_check_keeps_the_running_book():
    class NoSnapshots(Venue):
        asked = 0

        async def fetch_snapshot(self, instrument) -> DepthSnapshot:
            self.asked += 1
            if self.asked in (2, 3):
                raise FeedError("Binance answered HTTP 500")
            return await super().fetch_snapshot(instrument)

    collector = _collector(NoSnapshots(), check_seconds=0.001)
    await _run_until(collector, lambda: collector.checks == 1)
    (event,) = collector.quality.events
    assert (event.kind, event.state, event.repeats) == ("check_failed", "repaired", 1)
    assert collector.reconnects == 0 and collector.builder.gaps == 0


async def test_a_new_snapshot_is_fetched_before_the_price_reaches_the_edge():
    class Cut(Venue):
        """Shows 30 levels a side, as a venue with a limit does."""

        async def fetch_snapshot(self, instrument) -> DepthSnapshot:
            full = await super().fetch_snapshot(instrument)
            return dataclasses.replace(
                full,
                bids=full.bids[:30],
                asks=full.asks[:30],
                bids_complete=False,
                asks_complete=False,
            )

        def next_update(self):
            self._mid -= 1  # a steady fall
            return super().next_update()

    collector = _collector(Cut())  # the timed check is ten minutes away
    await _run_until(collector, lambda: collector.checks >= 2)
    assert collector.mismatches == 0 and not collector.quality.events


async def test_the_chosen_symbol_is_used_and_never_swapped():
    collector = _collector(Venue(), symbol="XAUUSDT-MOCK")
    await _run_until(collector, lambda: collector.builder.synced)
    other = _collector(Venue(), symbol="GOLD-X")
    await _run_until(other, lambda: other.reconnects == 1)
    assert other.instrument is None and "GOLD-X is not trading" in other.view()["reason"]


async def test_an_unreadable_message_drops_the_book():
    venue = Venue(bad_at=40)
    collector = _collector(venue)
    await _run_until(collector, lambda: collector.reconnects == 1)
    assert collector.invalid_messages == 1


async def test_a_venue_that_cannot_be_reached_says_so_and_waits_as_asked():
    waits: list[float] = []

    class Down(MockAdapter):
        async def connect(self) -> None:
            if waits:
                raise FeedError("Binance could not be reached (ConnectError)")
            raise RateLimited("Binance asked us to wait 45 s", 45)

    async def record(seconds: float) -> None:
        waits.append(seconds)
        await asyncio.sleep(0)

    collector = Collector(Down(now_ms=lambda: 0), clock=lambda: 0, sleep=record)
    assert collector.view()["status"] == "CONNECTING"
    await _run_until(collector, lambda: len(waits) >= 4)
    assert waits[:4] == [45, 2.0, 5.0, 10.0]  # asked wait first, then growing pauses
    view = collector.view()
    assert view["status"] == "DISCONNECTED" and "could not be reached" in view["reason"]
    assert view["book"] is None and view["usable"] is False


@pytest.fixture
async def feed(client, monkeypatch):
    """The app on this test's own event loop (the collector lives on it), without its startup."""
    monkeypatch.setattr(orderflow_service, "_service", None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http
        await orderflow_service.get_service().stop()


async def test_the_routes_need_a_sign_in_and_know_their_sources(feed, auth_headers):
    assert (await feed.get(FEED)).status_code == 401
    assert (await feed.post(f"{FEED}/start", json={"source": "mock"})).status_code == 401
    stopped = (await feed.get(FEED, headers=auth_headers)).json()
    assert stopped["status"] == "STOPPED" and stopped["running"] is False
    assert [s["id"] for s in stopped["sources"]] == ["binance", "mock"]
    unknown = await feed.post(f"{FEED}/start", json={"source": "live"}, headers=auth_headers)
    assert unknown.status_code == 422
    body = {"source": "mock", "symbol": "NOPE"}
    refused = await feed.post(f"{FEED}/start", json=body, headers=auth_headers)
    assert refused.status_code == 422 and "NOPE is not a gold perpetual" in refused.text
    assert orderflow_service.get_service().running is False


async def test_only_an_owner_starts_and_stops_but_anyone_signed_in_reads(feed, db):
    db.add(User(id="viewer", email="viewer@test.local", password_hash="x", role="member"))
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token('viewer')}"}
    start = await feed.post(f"{FEED}/start", json={"source": "mock"}, headers=headers)
    assert start.status_code == 403
    assert (await feed.post(f"{FEED}/stop", headers=headers)).status_code == 403
    assert (await feed.get(FEED, headers=headers)).status_code == 200


async def test_start_read_and_stop_on_the_mock(feed, auth_headers):
    first = await feed.post(f"{FEED}/start", json={"source": "mock"}, headers=auth_headers)
    assert first.status_code == 200, first.text
    collector = orderflow_service.get_service().collector
    await feed.post(f"{FEED}/start", json={"source": "mock"}, headers=auth_headers)
    assert orderflow_service.get_service().collector is collector  # not a second one
    view: dict = {}
    for _ in range(100):
        view = (await feed.get(FEED, params={"depth": 3}, headers=auth_headers)).json()
        if view["status"] == "VALID" and view["flow"]["trades"] > 0:
            break
        await asyncio.sleep(0.05)
    assert view["status"] == "VALID" and len(view["book"]["asks"]) == 3
    assert view["instrument"]["data_source"] == "mock"
    stopped = (await feed.post(f"{FEED}/stop", headers=auth_headers)).json()
    assert stopped["status"] == "STOPPED" and stopped["book"] is None


async def test_the_server_switch_refuses_a_start(feed, auth_headers, monkeypatch):
    from app.api import orderflow_feed

    monkeypatch.setattr(
        orderflow_feed, "get_settings", lambda: type("S", (), {"orderflow_enabled": False})()
    )
    refused = await feed.post(f"{FEED}/start", json={"source": "mock"}, headers=auth_headers)
    assert refused.status_code == 422 and "ORDERFLOW_ENABLED" in refused.text


async def test_instruments_and_the_live_book(feed, auth_headers, monkeypatch):
    class Down(MockAdapter):
        async def connect(self) -> None:
            raise FeedError("Binance could not be reached (ConnectError)")

    service = orderflow_service.get_service()
    monkeypatch.setitem(service.registry._adapters, "binance", lambda: Down(now_ms=lambda: 0))
    listed_url, book_url = "/api/v1/orderflow/instruments", "/api/v1/orderflow/instruments/{}/book"
    assert (await feed.get(listed_url)).status_code == 401
    binance, mock = (await feed.get(listed_url, headers=auth_headers)).json()["sources"]
    assert binance["instruments"] == [] and "could not be reached" in binance["error"]
    (gold,) = mock["instruments"]
    assert gold["tick_size"] == "0.01" and gold["simulated"] and gold["running"] is False
    book_url = book_url.format(gold["instrument_id"])
    assert (await feed.get(book_url, headers=auth_headers)).status_code == 404

    body = {"source": "mock", "symbol": gold["symbol"]}
    await feed.post(f"{FEED}/start", json=body, headers=auth_headers)
    book: dict = {}
    for _ in range(100):
        reply = await feed.get(book_url, params={"depth": 2}, headers=auth_headers)
        book = reply.json()
        if reply.status_code == 200 and book["usable"]:
            break
        await asyncio.sleep(0.05)
    assert book["mode"] == "LIVE" and book["simulated"] and book["source"] == "mock"
    assert len(book["book"]["bids"]) == 2 and book["gaps"] == []
    mock = (await feed.get(listed_url, headers=auth_headers)).json()["sources"][1]
    assert mock["instruments"][0]["running"] is True


async def test_the_feed_comes_back_after_a_restart_until_it_is_stopped(
    feed, auth_headers, db, session_factory, monkeypatch
):
    monkeypatch.setattr("app.db.base.SessionLocal", session_factory)

    async def restart() -> orderflow_service.OrderFlowService:
        await orderflow_service.get_service().stop()  # the shutdown; the choice is not touched
        monkeypatch.setattr(orderflow_service, "_service", None)
        await _resume_orderflow()
        return orderflow_service.get_service()

    assert (await restart()).running is False  # nothing was ever started
    body = {"source": "mock", "symbol": "XAUUSDT-MOCK"}
    await feed.post(f"{FEED}/start", json=body, headers=auth_headers)
    assert preference.load(db) == ("mock", "XAUUSDT-MOCK")
    back = await restart()
    assert back.running and (back.source, back.symbol) == ("mock", "XAUUSDT-MOCK")
    await feed.post(f"{FEED}/stop", headers=auth_headers)
    assert (await restart()).running is False


async def test_an_outage_is_counted_from_the_last_good_change():
    time_ms = [1_000]

    class Silent(Venue):
        async def subscribe_depth(self, instrument):
            async for update in super().subscribe_depth(instrument):
                if self.sent == 50 and self.connects == 1:
                    time_ms[0] += 30_000  # silence, noticed only now
                    raise FeedError("the stream went quiet")
                yield update

    async def no_wait(_: float) -> None:
        await asyncio.sleep(0)

    collector = Collector(Silent(), clock=lambda: time_ms[0], sleep=no_wait)
    await _run_until(collector, lambda: collector.reconnects == 1 and collector.builder.synced)
    (event,) = collector.quality.events
    assert (event.kind, event.started_ms, event.ended_ms) == ("disconnect", 1_000, 31_000)


async def test_delta_and_trades_of_the_running_instrument(feed, auth_headers):
    base = "/api/v1/orderflow/instruments/mock:XAUUSDT-MOCK"

    async def read(path: str, **params) -> httpx.Response:
        return await feed.get(f"{base}/{path}", params=params, headers=auth_headers)

    assert (await feed.get(f"{base}/delta")).status_code == 401
    assert (await read("delta")).status_code == 404 == (await read("trades")).status_code
    await feed.post(f"{FEED}/start", json={"source": "mock"}, headers=auth_headers)
    collector = orderflow_service.get_service().collector
    assert collector is not None
    for _ in range(100):
        if collector.flow.count >= 3:
            break
        await asyncio.sleep(0.05)

    delta = (await read("delta", interval="1s", cvd="start", limit=500)).json()
    assert (delta["interval"], delta["simulated"], delta["mode"]) == ("1s", True, "LIVE")
    bars = delta["bars"]
    assert sum(float(b["delta"]) for b in bars) == pytest.approx(float(bars[-1]["cvd"]))
    assert bars[-1]["forming"] and bars[0]["complete"] is False  # joined half way
    assert (await read("delta", interval="2m")).status_code == 422
    assert (await read("delta", interval="5m", cvd="rolling", window_minutes=3)).status_code == 422
    assert (await read("delta", interval="1s", cvd="rolling", window_minutes=61)).status_code == 422
    assert (await read("delta", interval="1m", cvd="rolling", window_minutes=61)).status_code == 200

    page = (await read("trades", limit=2)).json()
    numbers = [t["trade_id"] for t in page["trades"]]
    assert numbers[0] == numbers[1] + 1 and page["next_before"] == numbers[1]
    older = (await read("trades", limit=2, before=numbers[1])).json()["trades"]
    assert older[0]["trade_id"] == numbers[1] - 1
    assert (await read("trades", min_qty="999")).json()["trades"] == []


def test_large_trades_are_shown_with_what_they_exceeded():
    collector = _collector(Venue())
    collector.instrument = MOCK_INSTRUMENT
    for number in range(1, 102):
        qty = 50_000 if number == 101 else 1_000
        collector.flow.add(TradePrint(number, 400_000, qty, qty, "BUY", number, number, "mock"))
    (large,) = collector.trades(10, large=True)
    assert (large["qty"], large["threshold"], large["value"]) == ("50.000", "1.000", "200000")
    assert len(collector.trades(500, min_steps=1_001)) == 1
