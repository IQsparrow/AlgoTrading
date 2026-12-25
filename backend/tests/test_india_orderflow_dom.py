"""The Indian price ladder: known answers, what is unknown, what a browser is sent and when, and
who may open it (IOF-011)."""

from __future__ import annotations

import json
import time
from decimal import Decimal

import pytest
from starlette.websockets import WebSocketDisconnect

from app.api import orderflow_ws
from app.core.security import create_access_token
from app.db.models import User
from app.india_orderflow import service as module
from app.india_orderflow.book import Book
from app.india_orderflow.collector import Collector, State
from app.india_orderflow.dom import ASK_AT_LEAST, BID_AT_LEAST, imbalance, ladder, middle_row
from app.india_orderflow.events import BookLevel, BookPicture
from app.india_orderflow.providers.base import BookMode, Capabilities
from app.india_orderflow.service import IndiaFlowService
from app.india_orderflow.stream import DomRequest, DomStream
from tests.india_feed_kit import (
    DEEP_200,
    FREE_5,
    NIFTY,
    NIFTY_FUT,
    T0,
    SimulatedProvider,
    picture,
    tick,
)

URL = "/api/v1/india-orderflow/ws"
BOOK_URL = "/api/v1/india-orderflow/order-book"
FUT = NIFTY_FUT.id


def book_of(bids: dict[int, int], asks: dict[int, int], expected: int = 5) -> Book:
    book = Book(BookMode.PICTURE, expected)
    bid = tuple(BookLevel(p, q) for p, q in sorted(bids.items(), reverse=True))
    ask = tuple(BookLevel(p, q) for p, q in sorted(asks.items()))
    assert book.picture(BookPicture("SIM", FUT, T0, bid, ask, 5, exchange_ms=T0))
    return book


# --- the ladder ---------------------------------------------------------------------------------


def test_a_hole_inside_the_range_is_empty_and_beyond_the_last_level_is_unknown():
    book = book_of({100: 65, 98: 130}, {101: 195, 104: 260})
    rows = {r.row: (r.bid, r.ask, r.bid_total, r.ask_total) for r in ladder(book, 100, 6, 1)}
    assert list(rows) == list(range(106, 93, -1))  # highest price first
    assert rows[105] == (0, None, 0, None)
    assert rows[104] == (0, 260, 0, 455)
    assert rows[102] == (0, 0, 0, 195)
    assert rows[101] == (0, 195, 0, 195)
    assert rows[100] == (65, 0, 65, 0)
    assert rows[99] == (0, 0, 65, 0)
    assert rows[98] == (130, 0, 195, 0)
    assert rows[97] == (None, 0, None, 0)


def test_a_row_only_partly_inside_the_range_says_at_least():
    book = book_of({100: 65, 98: 130}, {101: 195, 104: 260})
    rows = {r.row: r for r in ladder(book, 20, 3, 5)}
    assert (rows[20].bid, rows[20].ask, rows[20].marks) == (65, 455, 0)  # 100 to 104, all known
    assert (rows[19].bid, rows[19].bid_total, rows[19].marks) == (130, 195, BID_AT_LEAST)
    assert (rows[21].ask, rows[18].bid) == (None, None)
    wide = {r.row: r for r in ladder(book, 10, 1, 10)}
    assert wide[10].marks == ASK_AT_LEAST and wide[10].ask == 455


def test_one_empty_side_is_unknown_and_the_other_is_still_shown():
    """A contract at its upper limit has buyers and no sellers."""
    book = book_of({100: 65}, {})
    assert middle_row(book, 1) == 100
    rows = {r.row: r for r in ladder(book, 100, 5, 1)}
    assert rows[100].bid == 65 and {r.ask for r in rows.values()} == {None}
    assert imbalance(book, 1) is None
    assert middle_row(Book(BookMode.PICTURE, 5), 1) is None


def test_no_row_below_the_lowest_price():
    book = book_of({2: 65, 1: 65}, {3: 65})
    assert ladder(book, 2, 5, 1)[-1].row == 1
    assert ladder(book, 0, 5, 5)[-1].row == 0


def test_the_balance_needs_that_many_levels_on_both_sides():
    book = book_of({100: 300, 99: 100}, {101: 100, 102: 100})
    assert imbalance(book, 1) == Decimal("0.50")
    assert imbalance(book, 2) == Decimal("0.33")
    assert imbalance(book, 5) is None
    assert str(imbalance(book_of({100: 999}, {101: 1000}), 1)) == "0.00"  # not "-0.00"


@pytest.mark.parametrize("size", [1, 2, 5, 10])
def test_every_visible_quantity_is_in_the_ladder_once(size):
    """200 levels a side, as on a paid feed."""
    book = Book(BookMode.PICTURE, 200)
    assert book.picture(picture(NIFTY_FUT, 240_000, 240_001, 200))
    rows = ladder(book, middle_row(book, size) or 0, 210, size)
    figures = book.figures()
    assert figures and sum(r.bid or 0 for r in rows) == figures.bid_qty
    assert sum(r.ask or 0 for r in rows) == figures.ask_qty
    assert max(r.bid_total or 0 for r in rows) == figures.bid_qty
    assert max(r.ask_total or 0 for r in rows) == figures.ask_qty


# --- what a browser is sent ---------------------------------------------------------------------


class Clock:
    now = T0


async def feed(caps: Capabilities = FREE_5, clock: Clock | None = None) -> Collector:
    clock = clock or Clock()
    made = Collector(SimulatedProvider(caps), now_ms=lambda: clock.now)
    await made.watch([(NIFTY, "I"), (NIFTY_FUT, "F")])
    made.state = State.LIVE
    return made


async def test_the_whole_ladder_then_only_when_something_changed():
    source = await feed()
    stream = DomStream(DomRequest(FUT, half=6), lambda: source)
    first = stream.next()
    assert first and (first["type"], first["status"]) == ("snapshot", "UNKNOWN")
    assert (first["reason"], first["data"]["rows"]) == ("nothing received yet", None)
    source.take(tick(NIFTY_FUT, 240_000, last_qty=75, day_volume=900, total_buy_qty=5000))
    source.take(picture(NIFTY_FUT, 240_000, 240_001, 5))
    sent = stream.next()
    assert sent and (sent["type"], sent["seq"]) == ("update", 2)
    assert (sent["status"], sent["best"]) == ("PROVIDER_AGGREGATED", [240_000, 240_001])
    assert (sent["provider"], sent["simulated"]) == ("SIM_FREE_5", True)
    data = sent["data"]
    assert len(data["rows"]) == 13 and data["rows"][6] == (240_000, 100, 0, 100, 0, 0)
    assert data["figures"] == {
        "spread": "0.1",
        "bid_qty": 510,
        "ask_qty": 510,
        "mid": "24000.05",
        "microprice": "24000.05",
        "weighted_mid": "24000.05",
        "ratio": "1.00",
        "imbalance": "0.00",
    }
    assert data["imbalance"] == [(1, "0.00"), (5, "0.00")]  # never more levels than the feed has
    assert (data["last"], data["day_volume"], data["total_buy_qty"]) == (240_000, 900, 5000)
    assert (data["total_sell_qty"], data["open_interest"]) == (None, None)  # not sent: not zero
    assert (data["book_ms"], data["lot_size"], data["levels"]) == (T0, 75, 5)
    json.dumps(sent)
    assert stream.next() is None


async def test_the_rows_stay_until_the_price_has_gone_half_the_way():
    source = await feed()
    stream = DomStream(DomRequest(FUT, half=10), lambda: source)

    def middle(best: int) -> int:
        source.take(picture(NIFTY_FUT, best, best + 1, 5))
        sent = stream.next()
        assert sent
        return int(sent["data"]["rows"][10][0])

    assert [middle(p) for p in (1000, 1005, 1006, 1002)] == [1000, 1000, 1006, 1006]


async def test_a_quiet_book_is_shown_as_stale_and_a_broken_one_not_at_all():
    clock = Clock()
    source = await feed(clock=clock)
    stream = DomStream(DomRequest(FUT), lambda: source)
    source.take(picture(NIFTY_FUT, 1000, 1001, 5))
    stream.next()
    clock.now = T0 + 7_000
    stale = stream.next()
    assert stale and (stale["status"], stale["reason"]) == ("STALE", "no message for 7 s")
    assert stale["data"]["rows"]
    source.take(picture(NIFTY_FUT, 1001, 1000, 5, at=clock.now))  # crossed
    bad = stream.next()
    assert bad and (bad["best"], bad["data"]["rows"], bad["data"]["figures"]) == (None, None, None)
    assert "best bid" in bad["reason"]
    source.take(picture(NIFTY_FUT, 1000, 1001, 5, at=clock.now))
    source._broken("the feed failed", State.RECONNECTING)
    lost = stream.next()
    assert lost and (lost["status"], lost["data"]["rows"]) == ("GAP_DETECTED", None)


async def test_a_closed_market_shows_no_quantities_as_if_they_were_current():
    clock = Clock()
    source = await feed(clock=clock)
    source.take(picture(NIFTY_FUT, 1000, 1001, 5))
    clock.now = T0 + 9 * 3600 * 1000  # 18:45 in India
    sent = DomStream(DomRequest(FUT), lambda: source).next()
    assert sent and (sent["status"], sent["reason"]) == ("UNKNOWN", "market closed")
    assert sent["data"]["rows"] is None and sent["best"] is None


async def test_a_stopped_feed_and_a_contract_that_is_not_there():
    sources: list[Collector | None] = [None]
    stream = DomStream(DomRequest(FUT), lambda: sources[0])
    off = stream.next()
    assert off and (off["status"], off["data"]) == ("STOPPED", {}) and stream.next() is None
    sources[0] = await feed(DEEP_200)
    sources[0].take(picture(NIFTY_FUT, 1000, 1001, 200))
    on = stream.next()
    assert on and [n for n, _ in on["data"]["imbalance"]] == [1, 5, 10, 20, 50]
    for wrong in ("NSE_FO:NIFTY:2027-01-26:FUT", NIFTY.id):  # an index has no book
        sent = DomStream(DomRequest(wrong), lambda: sources[0]).next()
        assert sent and (sent["status"], sent["data"]) == ("STOPPED", {})
        assert sent["reason"] == "This contract is not on the feed."


# --- the connection and the route ---------------------------------------------------------------


@pytest.fixture
async def live(monkeypatch, session_factory, user) -> IndiaFlowService:
    service = IndiaFlowService()
    service.source, service.user_id = "upstox", user.id
    service.collector = await feed()
    service.collector.take(picture(NIFTY_FUT, 1000, 1001, 5))
    monkeypatch.setattr(module, "_service", service)
    monkeypatch.setattr("app.db.base.SessionLocal", session_factory)
    orderflow_ws._open.clear()
    return service


SUBSCRIBE = {"type": "subscribe", "channel": "dom", "instrument_id": FUT, "params": {"half": 5}}


def person(db, name: str, role: str) -> User:
    made = User(email=f"{name}@example.com", password_hash="x", role=role)
    db.add(made)
    db.commit()
    return made


def auth(user: User) -> dict[str, str]:
    return {"type": "auth", "token": create_access_token(user.id)}


def closed_with(client, *messages) -> int:
    with client.websocket_connect(URL) as socket:
        for message in messages:
            socket.send_json(message)
        with pytest.raises(WebSocketDisconnect) as closed:
            for _ in range(20):
                socket.receive_json()
    return closed.value.code


def test_the_owner_gets_the_ladder_and_can_change_it(client, live, user):
    with client.websocket_connect(URL, headers={"origin": "http://testserver"}) as socket:
        socket.send_json(auth(user))
        socket.send_json(SUBSCRIBE)
        first = socket.receive_json()
        assert first["type"] == "snapshot" and len(first["data"]["rows"]) == 11
        socket.send_json({**SUBSCRIBE, "params": {"half": 8, "row": 5}})
        again = socket.receive_json()
        assert (again["type"], again["seq"], len(again["data"]["rows"])) == ("snapshot", 1, 17)
    for _ in range(200):
        if not orderflow_ws._open:
            break
        time.sleep(0.01)
    assert not orderflow_ws._open


def test_a_member_is_refused_and_another_owner_gets_no_data(client, live, db):
    assert closed_with(client, SUBSCRIBE) == 4401
    assert closed_with(client, auth(person(db, "member", "member")), SUBSCRIBE) == 4403
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(person(db, "second", "owner")))
        socket.send_json(SUBSCRIBE)
        sent = socket.receive_json()
        assert (sent["status"], sent["best"], sent["data"]) == ("STOPPED", None, {})


def test_an_owner_who_becomes_a_member_is_cut_off(client, live, user, db, monkeypatch):
    monkeypatch.setattr(orderflow_ws, "RECHECK_SECONDS", 0.2)
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(user))
        socket.send_json(SUBSCRIBE)
        socket.receive_json()
        user.role = "member"
        db.commit()
        with pytest.raises(WebSocketDisconnect) as closed:
            for _ in range(20):
                socket.receive_json()
    assert closed.value.code == 4403


def test_other_channels_and_sizes_are_not_understood(client, live, user):
    for wrong in (
        {**SUBSCRIBE, "channel": "footprint"},
        {**SUBSCRIBE, "params": {"row": 3}},
        {**SUBSCRIBE, "params": {"half": 101}},
    ):
        assert closed_with(client, auth(user), wrong) == 4400


def test_the_route_gives_the_same_ladder(client, live, auth_headers, db):
    query = {"instrument_id": FUT, "half": 5}
    sent = client.get(BOOK_URL, params=query, headers=auth_headers).json()
    assert (sent["best"], len(sent["data"]["rows"]), "seq" in sent) == ([1000, 1001], 11, False)
    assert client.get(BOOK_URL, params={**query, "row": 3}, headers=auth_headers).status_code == 422
    other = person(db, "second", "owner")
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    hidden = client.get(BOOK_URL, params=query, headers=headers).json()
    assert (hidden["status"], hidden["data"]) == ("STOPPED", {})


def test_both_simulated_feeds_reach_the_ladder(client, monkeypatch, session_factory, auth_headers):
    service = IndiaFlowService()
    service.sessions = session_factory
    monkeypatch.setattr(module, "_service", service)
    base = "/api/v1/india-orderflow"
    with client:  # one event loop for all calls
        for source, levels in (("simulated", 5), ("simulated_deep", 200)):
            client.post(f"{base}/feed/start", json={"source": source}, headers=auth_headers)
            for _ in range(200):
                health = client.get(f"{base}/feed-health", headers=auth_headers).json()["health"]
                lines = [] if health is None else health["instruments"]
                future = next((x["id"] for x in lines if x["kind"] == "FUT" and x["books"]), None)
                if future is not None:
                    break
                time.sleep(0.01)
            query = {"instrument_id": future, "half": 100}
            sent = client.get(BOOK_URL, params=query, headers=auth_headers).json()
            seen = [row[1] for row in sent["data"]["rows"] if row[1]]
            assert (sent["simulated"], sent["data"]["levels"]) == (True, levels)
            assert len(seen) == 5 if levels == 5 else len(seen) > 40
        client.post(f"{base}/feed/stop", headers=auth_headers)
