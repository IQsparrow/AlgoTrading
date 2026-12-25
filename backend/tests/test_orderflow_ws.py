"""The live heatmap connection: sign-in, what is sent, and a browser that does not read (OF-401)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import time

import numpy as np
import pytest
import uvicorn
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import connect

from app.api import orderflow_ws
from app.core.security import create_access_token
from app.main import app
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.mock import MOCK_INSTRUMENT, MockAdapter
from app.orderflow.collector import Collector
from app.orderflow.heatmap import Sample
from app.orderflow.stream import HeatmapRequest, HeatmapStream
from app.orderflow.types import DepthSnapshot, DepthUpdate, TradePrint

URL = "/api/v1/orderflow/ws"
GOLD = MOCK_INSTRUMENT.instrument_id
NOW = 1_000_000_000


def collector(seconds: int = 0, width: int = 10, now: int = NOW) -> Collector:
    """A feed with a proven book at 100/101 and `seconds` columns that end at `now`."""
    made = Collector(MockAdapter(now_ms=lambda: now), clock=lambda: now)
    made.instrument = MOCK_INSTRUMENT
    made._connected = True
    made.builder.on_update(DepthUpdate(1, 10, 0, (), (), now, now))
    made.builder.on_snapshot(DepthSnapshot(10, ((100, 5),), ((101, 7),), now, now))
    rng = np.random.default_rng(1)
    made.heat.advance(now - seconds * 1000, None)
    for back in range(seconds - 1, -1, -1):
        cells = rng.integers(0, 2**31, width, dtype=np.uint32)
        half = width // 2
        made.heat.advance(now - back * 1000, Sample(5_000 - half, cells, 4_999, 5_000))
    return made


def trade(number: int, side: str = "BUY") -> TradePrint:
    return TradePrint(number, 100, 7, 7, side, NOW, NOW, "mock")  # type: ignore[arg-type]


def cells(column: dict) -> list[int]:
    return np.frombuffer(base64.b64decode(column["cells"]), dtype="<u4").tolist()


# --- what is sent -------------------------------------------------------------------------------


def test_a_snapshot_comes_in_parts_and_then_only_what_is_new():
    feed = collector(150)
    for number in range(1, 4):
        feed.flow.add(trade(number, "SELL" if number == 2 else "BUY"))
    stream = HeatmapStream(HeatmapRequest(GOLD, row=1, minutes=15), lambda: feed)
    parts = [stream.next(), stream.next(), stream.next()]
    assert [p["type"] for p in parts if p] == ["snapshot"] * 3
    data = [p["data"] for p in parts if p]
    assert [len(d["columns"]) for d in data] == [60, 60, 30]
    assert [(d["first"], d["last"]) for d in data] == [(True, False), (False, False), (False, True)]
    assert (data[0]["row"], data[0]["tick_size"], data[0]["step_size"]) == (1, "0.01", "0.001")
    assert data[0]["trades"] == [[1, NOW, 100, 7, 1], [2, NOW, 100, 7, -1], [3, NOW, 100, 7, 1]]
    times = [c["t"] for d in data for c in d["columns"]]
    assert times == [c.start_ms for c in feed.heat.columns]
    first = data[0]["columns"][0]
    assert cells(first) == feed.heat.columns[0].sample.cells.tolist() and first["first"] == 4_995
    assert parts[2] and parts[2]["best"] == [100, 101] and parts[2]["status"] == "VALID"
    assert parts[2]["simulated"] is True and parts[2]["mode"] == "LIVE"

    assert stream.next() is None  # nothing new: nothing is sent
    feed.heat.advance(NOW + 1000, Sample(4_995, np.ones(10, dtype=np.uint32), 4_999, 5_000))
    feed.flow.add(trade(5))
    feed.flow.add(trade(4))  # came late: still sent
    update = stream.next()
    assert update and (update["type"], update["seq"]) == ("update", 4)
    assert [c["t"] for c in update["data"]["columns"]] == [NOW]
    assert [t[0] for t in update["data"]["trades"]] == [5, 4]


def test_the_chosen_minutes_and_rows_are_kept():
    feed = collector(150)
    stream = HeatmapStream(HeatmapRequest(GOLD, row=5, minutes=1), lambda: feed)
    sent = stream.next()
    assert sent and len(sent["data"]["columns"]) == 59
    assert len(cells(sent["data"]["columns"][0])) == 2


def test_a_change_of_status_or_best_price_is_sent_without_new_data():
    feed = collector(1)
    stream = HeatmapStream(HeatmapRequest(GOLD), lambda: feed)
    stream.next()
    feed.builder.reset("an event is missing from the stream")
    sent = stream.next()
    assert sent and (sent["status"], sent["best"], sent["data"]) == ("RESYNCING", None, {})
    assert sent["reason"] == "an event is missing from the stream"
    assert stream.next() is None


def test_a_stopped_feed_says_so_and_a_new_one_begins_with_a_snapshot():
    feeds: list[Collector | None] = [None]
    stream = HeatmapStream(HeatmapRequest(GOLD), lambda: feeds[0])
    sent = stream.next()
    assert sent and sent["status"] == "STOPPED" and stream.next() is None
    feeds[0] = collector(2)
    again = stream.next()
    assert again and again["type"] == "snapshot" and again["data"]["first"] is True
    other = HeatmapStream(HeatmapRequest("binance_usdm:XAUUSDT"), lambda: feeds[0])
    wrong = other.next()  # never the numbers of another contract
    assert wrong and (wrong["status"], wrong["data"]) == ("STOPPED", {})


# --- the connection -----------------------------------------------------------------------------


@pytest.fixture
def live(monkeypatch, session_factory):
    service = orderflow_service.OrderFlowService()
    service.collector = collector(3)
    monkeypatch.setattr(orderflow_service, "_service", service)
    monkeypatch.setattr("app.db.base.SessionLocal", session_factory)
    orderflow_ws._open.clear()
    return service


def auth(user) -> dict:
    return {"type": "auth", "token": create_access_token(user.id)}


SUBSCRIBE = {"type": "subscribe", "channel": "heatmap", "instrument_id": GOLD, "params": {"row": 1}}


def all_closed() -> bool:
    """The server notices a closed browser a moment later."""
    for _ in range(200):
        if not orderflow_ws._open:
            return True
        time.sleep(0.01)
    return False


def refused_with(client, *messages) -> int:
    with client.websocket_connect(URL) as socket:
        for message in messages:
            socket.send_text(message if isinstance(message, str) else json.dumps(message))
        with pytest.raises(WebSocketDisconnect) as closed:
            for _ in range(20):
                socket.receive_json()
    return closed.value.code


def test_a_signed_in_browser_gets_the_heatmap(client, live, user):
    with client.websocket_connect(URL, headers={"origin": "http://testserver"}) as socket:
        socket.send_json(auth(user))
        socket.send_json(SUBSCRIBE)
        sent = socket.receive_json()
        assert sent["type"] == "snapshot" and len(sent["data"]["columns"]) == 3
        socket.send_json({**SUBSCRIBE, "params": {"row": 5}})  # another row size: a new snapshot
        again = socket.receive_json()
        assert again["type"] == "snapshot" and again["data"]["row"] == 5
    assert all_closed()


def test_one_connection_can_change_its_channel(client, live, user):
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(user))
        socket.send_json({**SUBSCRIBE, "channel": "footprint", "params": {"interval": "5m"}})
        first = socket.receive_json()
        assert (first["channel"], first["type"], first["seq"]) == ("footprint", "snapshot", 1)
        socket.send_json({**SUBSCRIBE, "channel": "dom", "params": {"half": 5}})
        second = socket.receive_json()
        assert (second["channel"], second["type"], second["seq"]) == ("dom", "snapshot", 1)
        assert len(second["data"]["rows"]) == 11
    assert all_closed()


def test_without_a_valid_sign_in_nothing_is_sent(client, live, user, db, monkeypatch):
    assert refused_with(client, SUBSCRIBE) == 4401
    assert refused_with(client, {"type": "auth", "token": "wrong"}) == 4401
    monkeypatch.setattr(orderflow_ws, "AUTH_SECONDS", 0.05)
    assert refused_with(client) == 4401  # silence
    user.is_active = False
    db.commit()
    assert refused_with(client, auth(user)) == 4401


def test_an_open_connection_ends_when_the_sign_in_does(client, live, user, db, monkeypatch):
    monkeypatch.setattr(orderflow_ws, "RECHECK_SECONDS", 0.2)
    with client.websocket_connect(URL) as socket:
        socket.send_json(auth(user))
        socket.send_json(SUBSCRIBE)
        assert socket.receive_json()["type"] == "snapshot"
        user.is_active = False
        db.commit()
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


@pytest.mark.parametrize(
    "message",
    [
        "not json",
        "x" * 5_000,
        {"type": "subscribe", "channel": "orders", "instrument_id": GOLD},
        {**SUBSCRIBE, "params": {"row": 3}},
        {**SUBSCRIBE, "params": {"minutes": 61}},
        {**SUBSCRIBE, "channel": "footprint", "params": {"interval": "1s"}},
        {**SUBSCRIBE, "channel": "footprint", "params": {"min_qty": "NaN"}},
        {**SUBSCRIBE, "channel": "dom", "params": {"half": 500}},
    ],
)
def test_a_message_that_is_not_understood_closes_it(client, live, user, message):
    assert refused_with(client, auth(user), message) == 4400


def test_another_site_cannot_open_it(client, live):
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(URL, headers={"origin": "https://example.org"}),
    ):
        pass


def test_a_fifth_screen_is_refused_and_a_closed_one_makes_room(client, live, user):
    with contextlib.ExitStack() as stack:
        for _ in range(4):
            socket = stack.enter_context(client.websocket_connect(URL))
            socket.send_json(auth(user))
            socket.send_json(SUBSCRIBE)
            assert socket.receive_json()["type"] == "snapshot"
        assert refused_with(client, auth(user)) == 4429
    assert all_closed()


async def test_a_browser_that_does_not_read_is_let_go_and_never_delays_the_book(
    live, user, monkeypatch
):
    """A real server and a real socket: 3,600 full columns (15 MB) for a reader that stops."""
    monkeypatch.setattr(orderflow_ws, "SEND_SECONDS", 0.7)
    live.collector = collector(3_600, width=800)
    server = uvicorn.Server(uvicorn.Config(app, port=0, lifespan="off", log_config=None))
    serving = asyncio.create_task(server.serve())
    beats: list[float] = []

    async def book() -> None:  # what the collector's own tasks need: the loop, every 10 ms
        loop = asyncio.get_running_loop()
        while True:
            start = loop.time()
            await asyncio.sleep(0.01)
            beats.append(loop.time() - start)

    beating = asyncio.create_task(book())
    try:
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        async with connect(f"ws://127.0.0.1:{port}{URL}", max_queue=1, max_size=None) as slow:
            await slow.send(json.dumps(auth(user)))
            await slow.send(json.dumps({**SUBSCRIBE, "params": {"row": 1, "minutes": 60}}))
            opened = False
            for _ in range(500):
                await asyncio.sleep(0.01)
                opened = opened or bool(orderflow_ws._open)
                if opened and not orderflow_ws._open:
                    break
            assert opened and not orderflow_ws._open  # served, then let go
            slow.transport.abort()
        assert max(beats) < 0.25, f"the loop stood still for {max(beats):.3f} s"
    finally:
        beating.cancel()
        server.should_exit = True
        await serving
