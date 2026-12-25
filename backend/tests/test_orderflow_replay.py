"""Replays (OF-701, OF-702): equal to live, the same each time, never ahead of the clock."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.errors import NotFoundError, ValidationError
from app.core.security import create_access_token
from app.db import base as database
from app.db.models import OfInstrument, OfQualityEvent, User
from app.orderflow import recorded, replay
from app.orderflow.adapters.base import FeedError
from app.orderflow.adapters.mock import MOCK_INSTRUMENT
from app.orderflow.collector import Collector
from app.orderflow.flow import HOUR, MINUTE
from app.orderflow.recorded import parts
from app.orderflow.replay import Replay, ReplayEngine, Replays, Window
from app.orderflow.stream import (
    DomRequest,
    DomStream,
    FootprintRequest,
    FootprintStream,
    HeatmapRequest,
    HeatmapStream,
)
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _recorder, _run

GOLD = MOCK_INSTRUMENT.instrument_id


class Rough(Venue):
    """Loses changes of the book and breaks the connection, at chosen events."""

    def __init__(self, *, lose_depth=(), cut_at=(), **options):
        super().__init__(**options)
        self.lose_depth, self.cut_at, self.events = set(lose_depth), set(cut_at), 0

    async def subscribe_depth(self, instrument):
        async for update in super().subscribe_depth(instrument):
            self.events += 1
            if self.events in self.cut_at:
                self.now += 7_000  # the time without a line
                raise FeedError("the line broke (test)")
            if self.events not in self.lose_depth:
                yield update


def state(source: Collector) -> bytes:
    """All that a screen can show, as bytes."""
    flow, book = source.flow, source.builder.book
    return json.dumps(
        {
            "heat": [
                (c.start_ms, c.sample.low, c.sample.bid, c.sample.ask, c.sample.cells.tolist())
                for c in source.heat.columns
            ],
            "minutes": [
                (bar.start_ms, bar.open, bar.high, bar.low, bar.close, bar.first_id, bar.last_id)
                + (bar.buy, bar.sell, bar.trades, sorted(levels.items()))
                for _, bar, levels in source.footprint.minutes()
            ],
            "flow": (flow.buy, flow.sell, flow.count, flow.missing, flow.last_id, flow.first_ms),
            "holes": [(h.first_id, h.last_id, h.start_ms, h.end_ms) for h in flow.holes],
            "tape": [(t.trade_id, t.price, t.qty, t.aggressor) for t in flow.trades],
            "large": [(x.trade.trade_id, x.threshold) for x in flow.large],
            "walls": [str(w) for w in [*source.walls.standing.values(), *source.walls.ended]],
            "wall_events": [str(e) for e in source.walls.events],
            "book": (sorted(book.bids.items()), sorted(book.asks.items())),
            "known": (source.builder.known_low, source.builder.known_high, source.builder.synced),
        }
    ).encode()


def messages(source: Collector) -> bytes:
    streams = [
        HeatmapStream(HeatmapRequest(GOLD, 5, 60), lambda: source),
        FootprintStream(FootprintRequest(GOLD, MINUTE, 10, 30, 3, Decimal(1)), lambda: source),
        DomStream(DomRequest(GOLD), lambda: source),
    ]
    sent = [m for s in streams for m in iter(s.next, None)]
    return json.dumps(sent).encode()


async def record(sessions, folder, venue, until, *, check_seconds=0.05) -> dict:
    """Records until the condition holds. Gives the live feed's state at the last recorded event."""
    collector = _collector(venue)
    collector._check_seconds = check_seconds
    rec = _recorder(collector, sessions, folder)
    live: dict = {}

    def done() -> bool:
        if not until(collector):
            return False
        collector.sink = None  # nothing after this moment is stored
        live.update(state=state(collector), messages=messages(collector), checks=collector.checks)
        live.update(gaps=collector.builder.gaps, backfilled=collector.backfilled, at=venue.now)
        live.update(reconnects=collector.reconnects, snapshots=collector.builder.snapshots)
        return True

    await _run(collector, done, rec)
    await rec.finish("the feed was stopped")
    return live


def found(db, folder) -> list:
    return parts(db, folder, db.scalars(select(OfInstrument.id)).first())


async def test_a_replay_equals_the_live_feed_twice(session_factory, db, tmp_path):
    venue = Rough(lose={40, 41, 300}, history=True, lose_depth={400}, cut_at={900, 901})

    def until(c):
        return venue.now > BEGIN + 4 * MINUTE and not c.flow.missing and c.builder.synced

    live = await record(session_factory, tmp_path, venue, until, check_seconds=0.01)
    assert live["gaps"] >= 1 and live["reconnects"] == 2 and live["backfilled"] == 3
    assert live["checks"] >= 2  # the book was renewed on the way, too

    seen = []
    for _ in range(2):
        engine = ReplayEngine(MOCK_INSTRUMENT, found(db, tmp_path), BEGIN)
        assert engine.advance(live["at"])
        seen.append((state(engine), messages(engine)))
        assert engine.reconnects == 0 and engine.builder.snapshots == live["snapshots"]
    assert seen[0] == seen[1]
    assert json.loads(seen[0][0]) == json.loads(live["state"])
    assert seen[0][0] == live["state"]
    assert seen[0][1] == live["messages"]


async def test_a_jump_shows_what_playing_to_that_moment_shows(
    session_factory, db, tmp_path, monkeypatch
):
    venue = Rough(history=True, lose_depth={700})
    end = BEGIN + 5 * MINUTE
    await record(session_factory, tmp_path, venue, lambda c: venue.now > end, check_seconds=0.02)
    monkeypatch.setattr(recorded, "WARM_BOOK_MS", MINUTE)
    monkeypatch.setattr(recorded, "JOIN_MS", 5_000)
    mine = found(db, tmp_path)
    played = ReplayEngine(MOCK_INSTRUMENT, mine, BEGIN)
    for at in range(BEGIN + 2 * MINUTE, end, 17_300):
        played.advance(at)
        jumped = ReplayEngine(MOCK_INSTRUMENT, mine, at)
        jumped.advance(at)
        a, b = json.loads(state(played)), json.loads(state(jumped))
        assert len(b["heat"]) >= 58 and len(b["heat"]) < len(a["heat"]) or at < BEGIN + 3 * MINUTE
        assert a.pop("heat")[-len(b["heat"]) :] == b.pop("heat")
        for seen in (a, b):  # a wall from before the book of a jump begins is seen later
            del seen["walls"], seen["wall_events"]
        assert a == b


async def test_a_jump_finds_the_walls_once_its_book_has_run_a_while(
    session_factory, db, tmp_path, monkeypatch
):
    venue, end = Venue(history=True), BEGIN + 6 * MINUTE
    await record(session_factory, tmp_path, venue, lambda c: venue.now > end)
    monkeypatch.setattr(recorded, "WARM_BOOK_MS", 3 * MINUTE)
    monkeypatch.setattr(recorded, "JOIN_MS", 5_000)
    mine, seen = found(db, tmp_path), []
    for first in (BEGIN, end):
        engine = ReplayEngine(MOCK_INSTRUMENT, mine, first)
        engine.advance(end)
        events = [e for e in engine.walls.events if e.at_ms > end - 100_000]
        now = sorted((w.side, w.price, w.qty) for w in engine.walls.confirmed)
        seen.append((now, [(e.kind, e.at_ms, e.side, e.price, e.qty) for e in events]))
    assert seen[0] == seen[1] and len(seen[0][1]) > 5


async def test_nothing_from_after_the_clock_is_shown(session_factory, db, tmp_path):
    venue = Rough(lose={50}, history=True)
    await record(session_factory, tmp_path, venue, lambda c: venue.now > BEGIN + 2 * MINUTE)
    whole = found(db, tmp_path)
    engine = ReplayEngine(MOCK_INSTRUMENT, whole, BEGIN)
    for at in range(BEGIN, BEGIN + 2 * MINUTE, 7_777):
        engine.advance(at)
        assert engine.venue_now() == at and engine.next_ms and engine.next_ms > at
        assert all(t.received_ts_ms <= at for t in engine.flow.trades)
        assert not engine.heat.columns or engine.heat.columns[-1].start_ms + 1000 <= at
        assert engine.builder.last_applied_ms is None or engine.builder.last_applied_ms <= at


async def test_recordings_are_joined_and_the_space_between_them_is_named(
    session_factory, db, tmp_path
):
    first = Venue(history=True)
    one = await record(session_factory, tmp_path, first, lambda c: first.now > BEGIN + MINUTE)
    second = Venue(begin=BEGIN + 20 * MINUTE, seed=9)
    two = await record(
        session_factory, tmp_path, second, lambda c: second.now > BEGIN + 21 * MINUTE
    )
    mine = found(db, tmp_path)
    assert [p.end_reason for p in mine] == ["the feed was stopped"] * 2
    engine = ReplayEngine(MOCK_INSTRUMENT, mine, BEGIN)
    engine.advance(BEGIN + 10 * MINUTE)
    count = engine.flow.count
    assert count and count == json.loads(one["state"])["flow"][2]
    assert engine.status().value == "DISCONNECTED" and engine.view()["book"] is None
    assert engine.last_error == "Not recorded: the feed was stopped"
    engine.advance(two["at"])
    assert engine.status().value == "VALID" and engine.last_error == ""
    # The mock begins at trade 1 again: its new trades still count.
    assert engine.flow.count == count + json.loads(two["state"])["flow"][2]
    ends = json.loads(state(engine))
    assert ends["book"] == json.loads(two["state"])["book"]
    assert ends["heat"][-50:] == json.loads(two["state"])["heat"][-50:]


async def test_trades_fetched_after_a_restart_are_there_in_the_replay(
    session_factory, db, tmp_path, monkeypatch
):
    from app.orderflow import recorder

    monkeypatch.setattr(recorder, "now_utc", lambda: datetime.fromtimestamp(BEGIN / 1000, UTC))
    first = Venue(history=True)
    await record(session_factory, tmp_path, first, lambda c: c.flow.count > 60)
    ended = max(first.log)
    second = Venue(begin=first.now + 9_000, history=True, first_trade=ended + 30, seed=3)
    second.log = {**first.log}
    for n in range(max(first.log) + 1, ended + 30):
        second.log[n] = first.log[ended].__class__(
            n, 400_000, 10, None, "SELL", first.now + n, first.now + n, "x"
        )
    live = await record(
        session_factory, tmp_path, second, lambda c: c.flow.count > 90 and not c.flow.missing
    )
    later = found(db, tmp_path)[1:]  # the second recording alone
    assert later[0].before is not None and live["backfilled"] >= 29
    engine = ReplayEngine(MOCK_INSTRUMENT, later, first.now)
    monkeypatch.setattr(engine.flow, "renumbered", lambda: None)  # a real venue goes on counting
    engine.advance(live["at"])
    assert state(engine) == live["state"]
    assert engine.quality.events[-1].state == "repaired"


async def test_a_day_recorded_only_in_part_knows_its_spans(session_factory, db, tmp_path):
    venue = Venue(begin=BEGIN + HOUR - 30_000)
    await record(session_factory, tmp_path, venue, lambda c: venue.now > BEGIN + HOUR + 30_000)
    (part,) = found(db, tmp_path)
    ((start, end),) = part.spans()
    assert start <= BEGIN + HOUR - 29_000 and end >= BEGIN + HOUR + 29_000
    assert db.scalars(select(OfQualityEvent)).all() == []


# --- the player -----------------------------------------------------------------------------------


@pytest.fixture
async def window(session_factory, db, tmp_path):
    venue = Venue()
    await record(session_factory, tmp_path, venue, lambda c: venue.now > BEGIN + 3 * MINUTE)
    later = Venue(begin=BEGIN + 60 * MINUTE)
    await record(session_factory, tmp_path, later, lambda c: later.now > BEGIN + 61 * MINUTE)
    end = later.now
    return Window(MOCK_INSTRUMENT, found(db, tmp_path), BEGIN, end)


async def _until(condition, seconds=8.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "never got there"
        await asyncio.sleep(0.01)


async def test_play_speed_pause_skip_and_end(window):
    player = Replay("u", window)
    try:
        await player.seek(BEGIN + MINUTE)
        assert player.view()["at"] == "2026-12-25T" + player.view()["at"][11:]
        assert player.engine.now == BEGIN + MINUTE and not player.playing
        await asyncio.sleep(0.2)
        assert player.engine.now == BEGIN + MINUTE

        player.speed, player.playing = 10, True
        began, at = time.monotonic(), player.engine.now
        await asyncio.sleep(1.0)
        ran = (player.engine.now - at) / 1000
        assert 0.7 * 10 * (time.monotonic() - began) < ran <= 10.5 * (time.monotonic() - began)
        player.playing = False
        at = player.engine.now
        await asyncio.sleep(0.2)
        assert player.engine.now == at

        await player.seek(BEGIN + 3 * MINUTE - 5_000)
        player.speed, player.playing = 60, True
        await _until(lambda: player.skipped is not None)  # 57 minutes in which nothing was stored
        assert player.engine.now >= BEGIN + 59 * MINUTE
        await _until(lambda: player.ended)
        assert not player.playing and player.view()["ended"]
    finally:
        player.close()


async def test_the_newest_jump_wins_and_a_lost_file_is_told(window, monkeypatch):
    player = Replay("u", window)
    try:
        await asyncio.gather(player.seek(BEGIN + 60 * MINUTE + 20_000), player.seek(BEGIN + 90_000))
        assert player.engine.now == BEGIN + 90_000 and not player.loading
        await player.seek(BEGIN - HOUR)  # held inside the window
        assert player.engine.now == BEGIN
        for part in window.parts:
            for files in part.files.values():
                for file in files:
                    file.path.unlink(missing_ok=True)
        await player.seek(BEGIN + 60 * MINUTE)
        assert "was deleted" in player.error and not player.loading
    finally:
        player.close()


async def test_one_replay_a_person_and_a_few_in_all(window, monkeypatch):
    monkeypatch.setattr(replay, "MOST_REPLAYS", 2)
    all_of_them = Replays()
    a = all_of_them.open("a", window)
    second = all_of_them.open("a", window)
    assert all_of_them.get("a", second.id) is second
    for user, number in (("a", a.id), ("b", second.id)):
        with pytest.raises(NotFoundError):
            all_of_them.get(user, number)
    all_of_them.open("b", window)
    with pytest.raises(ValidationError):
        all_of_them.open("c", window)
    second.used -= replay.IDLE_SECONDS + 1  # nobody looked at it for a while
    all_of_them.open("c", window)
    assert all_of_them.find("a", second.id) is None
    all_of_them.close_all()
    await asyncio.sleep(0)
    assert second._task.cancelled()


# --- routes ---------------------------------------------------------------------------------------

BASE = "/api/v1/orderflow/replays"


async def test_routes_and_the_socket(
    session_factory, db, tmp_path, client, auth_headers, monkeypatch
):
    from app.core.config import get_settings

    venue = Venue()
    await record(session_factory, tmp_path / "raw", venue, lambda c: venue.now > BEGIN + 2 * MINUTE)
    monkeypatch.setattr(get_settings(), "orderflow_data_dir", str(tmp_path))
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    token = create_access_token(member.id)
    other = {"Authorization": f"Bearer {token}"}

    assert client.get(f"{BASE}/days").status_code == 401
    (day,) = client.get(f"{BASE}/days", headers=other).json()["days"]
    assert (day["day"], day["simulated"], len(day["recorded"])) == ("2026-12-25", True, 1)
    body = {k: day[k] for k in ("instrument_id", "from", "to")}
    with client:  # one event loop for all calls
        for wrong, status in (
            ({"to": day["from"]}, 422),
            ({"to": "2026-12-27T00:00:00Z"}, 422),
            ({"from": "2026-12-25T10:00:00"}, 422),
            ({"from": "2026-12-24T10:00:00Z", "to": "2026-12-24T11:00:00Z"}, 404),
            ({"instrument_id": "x:Y"}, 404),
        ):
            assert client.post(BASE, headers=other, json=body | wrong).status_code == status
        opened = client.post(BASE, headers=other, json=body | {"at": _at(60_000)}).json()
        one = f"{BASE}/{opened['id']}"
        assert (opened["mode"], opened["status"], opened["playing"]) == ("REPLAY", "VALID", False)
        assert opened["at"][:23] == _at(60_000)[:23]
        assert client.get(one, headers=auth_headers).status_code == 404  # someone else's
        assert client.patch(one, headers=other, json={"speed": 3}).status_code == 422

        delta = client.get(f"{one}/delta", headers=other).json()
        assert delta["mode"] == "REPLAY" and delta["bars"][-1]["time"][:23] <= _at(60_000)[:23]
        rolling = client.get(
            f"{one}/delta?cvd=rolling&window_minutes=1440&interval=1s", headers=other
        )
        assert rolling.status_code == 422
        tape = client.get(f"{one}/trades?limit=5", headers=other).json()["trades"]
        assert len(tape) == 5 and all(t["time"][:23] <= _at(60_000)[:23] for t in tape)

        day = client.get(f"{one}/volume-profile", headers=other).json()
        bars = client.get(f"{one}/indicators", headers=other).json()["bars"]
        assert day["mode"] == "REPLAY" and day["to"][:23] == _at(60_000)[:23]
        assert bars[-1]["time"][:23] == _at(60_000)[:23] and bars[-1]["vwap"] == day["vwap"]
        assert client.get(f"{one}/volume-profile", headers=auth_headers).status_code == 404

        def ask(socket, **more):
            message = {"type": "subscribe", "channel": "heatmap", "instrument_id": GOLD}
            socket.send_json(message | {"params": {"row": 5, "minutes": 5}} | more)
            return socket.receive_json()

        with client.websocket_connect("/api/v1/orderflow/ws") as socket:
            socket.send_json({"type": "auth", "token": token})
            first = ask(socket, replay_id=opened["id"])
            assert (first["mode"], first["type"], first["status"]) == (
                "REPLAY",
                "snapshot",
                "VALID",
            )
            assert first["data"]["columns"][-1]["t"] == BEGIN + 59_000
            moved = client.patch(one, headers=other, json={"at": _at(20_000), "speed": 60}).json()
            assert moved["at"][:23] == _at(20_000)[:23] and moved["speed"] == 60
            again = socket.receive_json()
            while not again["data"].get("first"):  # a jump back: the screen begins anew
                again = socket.receive_json()
            assert again["data"]["columns"][-1]["t"] == BEGIN + 19_000
            client.patch(one, headers=other, json={"playing": True})
            assert socket.receive_json()["data"]["columns"][0]["t"] == BEGIN + 20_000
            live = ask(socket)  # without a replay: the live feed, which is stopped
            while live["mode"] != "LIVE":
                live = socket.receive_json()
            assert live["status"] == "STOPPED"
        assert client.delete(one, headers=other).json() == {"closed": True}
        assert client.get(one, headers=other).status_code == 404


def _at(ms: int) -> str:
    moment = datetime.fromtimestamp((BEGIN + ms) / 1000, UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
