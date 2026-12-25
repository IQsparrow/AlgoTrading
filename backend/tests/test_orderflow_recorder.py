"""Recordings (OF-601 to OF-604): files, minutes, crash, clean-up, backfill, reading back."""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime, timedelta

import numpy as np
import pyarrow.parquet as pq
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.core.security import create_access_token
from app.core.time import now_utc
from app.db.models import (
    OfFile,
    OfHeatmapMinute,
    OfMinute,
    OfQualityEvent,
    OfRecording,
    User,
)
from app.orderflow import history, recorder
from app.orderflow import service as orderflow_service
from app.orderflow.adapters.base import FeedError
from app.orderflow.adapters.mock import MOCK_INSTRUMENT, MockAdapter
from app.orderflow.book import BookBuilder
from app.orderflow.collector import Collector
from app.orderflow.files import RawFiles, leftovers, to_parquet, trade_row
from app.orderflow.flow import DAY, HOUR, MINUTE, TradeFlow
from app.orderflow.heatmap import Column, Sample
from app.orderflow.packing import (
    pack_levels,
    pack_seconds,
    pack_summary,
    unpack_levels,
    unpack_seconds,
    unpack_summary,
)
from app.orderflow.recorder import GB, Keep, Limits, Recorder, purge, recover
from app.orderflow.types import DepthSnapshot, DepthUpdate, TradePrint

BEGIN = 1_798_200_000_000 // HOUR * HOUR  # a whole hour on 2026-12-25


class Venue(MockAdapter):
    """The mock on its own clock: each event comes 100 ms after the one before. It can lose trades
    and, unlike the mock, answer for them later."""

    def __init__(self, *, begin=BEGIN, lose=(), history=False, first_trade=1, seed=7):
        self.now = begin
        super().__init__(now_ms=lambda: self.now, interval=0, seed=seed)
        self.lose, self.trade_history = set(lose), history
        self._trade_id = first_trade - 1
        self.log: dict[int, TradePrint] = {}
        self.asked: list[tuple[int, int]] = []
        self.refuse = 0

    async def subscribe_depth(self, instrument):
        while True:
            await asyncio.sleep(0)
            self.now += 100
            yield self.next_update()

    async def subscribe_trades(self, instrument):
        while True:
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            trade = self.next_trade()
            self.log[trade.trade_id] = trade
            if trade.trade_id not in self.lose:
                yield trade

    async def fetch_trades(self, instrument, from_id, limit):
        self.asked.append((from_id, limit))
        if self.refuse:
            self.refuse -= 1
            raise FeedError("not now (test)")
        return [self.log[n] for n in range(from_id, from_id + limit) if n in self.log]


def _collector(venue: Venue) -> Collector:
    async def no_wait(_: float) -> None:
        await asyncio.sleep(0)

    return Collector(venue, clock=lambda: venue.now, sleep=no_wait)


def _recorder(collector, sessions, folder, **options) -> Recorder:
    options = {"flush_seconds": 0.02, "free": lambda _: 100 * GB, **options}
    return Recorder(collector, sessions, Limits(folder), **options)


async def _run(collector, done, rec=None, seconds=20.0) -> None:
    """Until `done`, then stop the feed as the service does."""
    task = asyncio.create_task(collector.run())
    if rec is not None:
        rec.start()
    end = asyncio.get_running_loop().time() + seconds
    while not done():
        if asyncio.get_running_loop().time() > end:
            pytest.fail("never got there")
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def _table(folder, rows, kind):
    found = [r for r in rows if r.kind == kind]
    return [x for r in found for x in pq.read_table(folder / r.path).to_pylist()]


# --- packing --------------------------------------------------------------------------------------


def _column(second: int, low: int, cells: list[int]) -> Column:
    return Column(second * 1000, Sample(low, np.array(cells, dtype=np.uint32), low + 1, low + 2))


def test_a_minute_of_the_heatmap_survives_packing():
    rng = random.Random(1)
    columns = [
        _column(s, 1000 + s % 7, [rng.choice((0, 0, 0, 5, 2**32 - 1)) for _ in range(50 + s % 5)])
        for s in range(60)
    ]
    back = unpack_seconds(pack_seconds(columns))
    assert [(c.start_ms, c.sample.low, c.sample.bid, c.sample.ask) for c in back] == [
        (c.start_ms, c.sample.low, c.sample.bid, c.sample.ask) for c in columns
    ]
    assert all(
        np.array_equal(a.sample.cells, b.sample.cells) for a, b in zip(back, columns, strict=True)
    )


def test_a_summary_holds_only_prices_known_all_the_time():
    packed = pack_summary([_column(0, 10, [1, 2, 3]), _column(1, 11, [4, 9, 7])])
    found = unpack_summary(packed)
    # Tick 10 was unknown in the second column and tick 13 in the first.
    assert (found.low, found.average.tolist(), found.largest.tolist()) == (11, [3, 6], [4, 9])
    assert (found.bid, found.ask) == (12, 13)  # as at the end of the minute
    apart = unpack_summary(pack_summary([_column(0, 10, [1]), _column(1, 50, [1])]))
    assert len(apart.average) == 0


def test_prices_of_a_minute_survive_packing():
    assert unpack_levels(pack_levels({5: [1, 2], 3: [0, 7]})) == {3: (0, 7), 5: (1, 2)}


# --- files ----------------------------------------------------------------------------------------


def _trades(count: int, first: int = 1) -> list:
    return [
        trade_row(n, TradePrint(n, 100, 5, None, "BUY", BEGIN + n, BEGIN + n, "x"), False)
        for n in range(first, first + count)
    ]


def test_each_hour_is_a_file_that_explains_itself(tmp_path):
    files = RawFiles(tmp_path, MOCK_INSTRUMENT, "a" * 32)
    files.write("trade", _trades(3), BEGIN)
    files.write("trade", _trades(2, 4), BEGIN - 5_000)  # the clock was set back: same file
    files.write("trade", _trades(1, 6), BEGIN + HOUR)
    files.close()
    one, two = files.finished
    assert (one.rows, one.first_id, one.last_id, one.complete) == (5, 1, 5, True)
    assert (one.first_ms, one.last_ms, two.rows) == (BEGIN + 1, BEGIN + 5, 1)
    about = pq.read_schema(tmp_path / one.path).metadata[b"orderflow"]
    assert b'"tick_size": "0.01"' in about and b'"simulated": true' in about
    assert not list(tmp_path.rglob("*.part")) and not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("cut", [0, 1, 200, 5_000])
def test_a_cut_off_file_keeps_every_whole_write(tmp_path, cut):
    files = RawFiles(tmp_path, MOCK_INSTRUMENT, "a" * 32)
    for i in range(4):
        files.write("trade", _trades(100, i * 100 + 1), BEGIN)
    files.abandon()  # what a killed server leaves
    (part,) = leftovers(tmp_path)
    data = part.read_bytes()
    part.write_bytes(data[: len(data) - cut])
    info = to_parquet(tmp_path, part)
    assert info is not None and not info.complete
    assert info.rows == (400 if cut == 0 else 300)
    assert info.last_id == info.rows and not part.exists()


def test_a_file_without_a_whole_write_is_removed(tmp_path):
    files = RawFiles(tmp_path, MOCK_INSTRUMENT, "a" * 32)
    files.write("trade", _trades(1), BEGIN)
    files.abandon()
    (part,) = leftovers(tmp_path)
    part.write_bytes(part.read_bytes()[:20])
    assert to_parquet(tmp_path, part) is None and not part.exists()


# --- the recorder ---------------------------------------------------------------------------------


async def test_a_recording_holds_what_the_feed_saw(session_factory, db, tmp_path):
    venue = Venue()
    collector = _collector(venue)
    rec = _recorder(collector, session_factory, tmp_path)
    await _run(collector, lambda: venue.now > BEGIN + 3 * MINUTE + 20_000, rec)
    await rec.finish("the feed was stopped")

    (session,) = db.scalars(select(OfRecording)).all()
    assert (session.status, session.end_reason) == ("ended", "the feed was stopped")
    assert session.ended_at is not None and rec.waiting == 0
    files = db.scalars(select(OfFile)).all()
    assert {f.kind for f in files} == {"depth", "snapshot", "trade"}
    assert all(f.complete for f in files)

    # The book rebuilt from the files is the book of the feed at its last event.
    builder = BookBuilder()
    events = [("d", x) for x in _table(tmp_path, files, "depth")]
    events += [("s", x) for x in _table(tmp_path, files, "snapshot")]
    for kind, x in sorted(events, key=lambda e: e[1]["seq"]):
        sides = [
            tuple(zip(x[f"{side}_ticks"], x[f"{side}_steps"], strict=True))
            for side in ("bid", "ask")
        ]
        times = (x["exchange_ms"], x["received_ms"])
        if kind == "s":
            builder.on_snapshot(DepthSnapshot(x["last_update_id"], *sides, *times))
        else:
            ids = (x["first_id"], x["final_id"], x["prev_final_id"])
            builder.on_update(DepthUpdate(*ids, *sides, *times))
    assert builder.synced and builder.applied == collector.builder.applied > 1_800
    assert builder.book.bids == venue._bids and builder.book.asks == venue._asks

    # Every trade once, and every minute and second as the engines had them.
    trades = _table(tmp_path, files, "trade")
    assert [t["trade_id"] for t in trades] == list(range(1, collector.flow.count + 1))
    minutes = db.scalars(select(OfMinute).order_by(OfMinute.start_ms)).all()
    assert len(minutes) == 4
    for stored, (_, bar, levels) in zip(minutes, collector.footprint.minutes(), strict=True):
        assert (stored.start_ms, stored.close, stored.buy) == (bar.start_ms, bar.close, bar.buy)
        assert unpack_levels(stored.levels) == {p: tuple(v) for p, v in levels.items()}
    seconds = [
        c
        for m in db.scalars(select(OfHeatmapMinute).order_by(OfHeatmapMinute.start_ms))
        for c in unpack_seconds(m.seconds)
    ]
    assert len(seconds) == len(collector.heat.columns) >= 199
    for a, b in zip(seconds, collector.heat.columns, strict=True):
        assert a.start_ms == b.start_ms and np.array_equal(a.sample.cells, b.sample.cells)


async def test_after_a_crash_the_files_are_saved_and_the_gap_is_named(
    session_factory, db, tmp_path
):
    venue = Venue()
    collector = _collector(venue)
    rec = _recorder(collector, session_factory, tmp_path)
    await _run(collector, lambda: rec.rows["depth"] > 900, rec)
    rec._task.cancel()  # killed: nothing was closed
    await asyncio.gather(rec._task, return_exceptions=True)
    await asyncio.sleep(0.3)  # the write that was running in its thread
    written = dict(rec.rows)
    rec._files.abandon()

    assert recover(session_factory, tmp_path) == 1
    (session,) = db.scalars(select(OfRecording)).all()
    assert session.status == "interrupted" and "stopped without closing" in session.end_reason
    files = db.scalars(select(OfFile)).all()
    assert not any(f.complete for f in files)
    assert {f.kind: f.rows for f in files} == {k: v for k, v in written.items() if v}
    assert recover(session_factory, tmp_path) == 0

    again = _collector(Venue(begin=BEGIN + HOUR))
    second = _recorder(again, session_factory, tmp_path)
    await _run(again, lambda: second.rows["depth"] > 20, second)
    await second.finish("x")
    (gap,) = db.scalars(select(OfQualityEvent).where(OfQualityEvent.kind == "not_recorded"))
    assert gap.session_id == second.session_id and gap.number == 0
    assert "stopped without closing" in gap.detail


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"max_waiting": 50, "flush_seconds": 5}, "faster than they could be stored"),
        ({"free": lambda _: 4 * GB}, "only 4.0 GB of disk space"),
    ],
)
async def test_a_recording_that_cannot_go_on_ends_and_says_so(
    session_factory, db, tmp_path, options, reason
):
    collector = _collector(Venue())
    rec = _recorder(collector, session_factory, tmp_path, **options)
    await _run(collector, lambda: rec.status == "failed", rec)
    assert reason in rec.end_reason and collector.sink is None
    await rec.finish("too late to change it")
    session = db.get(OfRecording, rec.session_id)
    assert session.status == "failed" and reason in session.end_reason
    faults = db.scalars(select(OfQualityEvent)).all()
    assert any(reason in f.detail and f.kind in ("recorder", "disk") for f in faults)
    assert db.scalars(select(OfFile)).all()  # what came before is kept


async def test_a_full_disk_ends_the_recording_but_not_the_feed(
    session_factory, db, tmp_path, monkeypatch
):
    collector = _collector(Venue())
    rec = _recorder(collector, session_factory, tmp_path)

    def full(self, rows):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("app.orderflow.files.OpenFile.write", full)
    await _run(collector, lambda: rec.status == "failed" and collector.builder.applied > 500, rec)
    await rec.finish("too late to change it")
    assert "No space left on device" in db.get(OfRecording, rec.session_id).end_reason
    assert collector.reconnects == 0


async def test_minutes_wait_while_the_database_is_away(session_factory, db, tmp_path):
    away = True

    def sessions():
        if away:
            raise OperationalError("select", {}, Exception("away"))
        return session_factory()

    venue = Venue()
    collector = _collector(venue)
    rec = _recorder(collector, sessions, tmp_path)
    await _run(collector, lambda: rec.last_error and venue.now > BEGIN + 2 * MINUTE, rec)
    assert rec.status == "recording" and rec.stored_minutes == 0 and rec.rows["depth"] > 0
    away = False
    await rec.finish("done")
    assert rec.last_error == "" and db.get(OfRecording, rec.session_id).status == "ended"
    assert sum(m.trades for m in db.scalars(select(OfMinute))) == collector.flow.count


# --- lost trades ----------------------------------------------------------------------------------


async def test_lost_trades_are_fetched_from_the_history(session_factory, db, tmp_path):
    venue = Venue(lose={5, 6, 7, 20}, history=True)
    venue.refuse = 1
    collector = _collector(venue)
    rec = _recorder(collector, session_factory, tmp_path)
    await _run(collector, lambda: collector.backfilled == 4 and collector.flow.count > 60, rec)
    await rec.finish("done")
    flow = collector.flow
    assert (flow.missing, flow.count) == (0, flow.last_id) and not flow.holes
    assert venue.asked[:2] == [(5, 3), (5, 3)]  # asked again after the refusal
    assert [t.trade_id for t in flow.trades if t.trade_id in venue.lose] == []  # no news
    faults = db.scalars(select(OfQualityEvent)).all()
    assert [(f.kind, f.state, f.from_id, f.to_id) for f in faults] == [
        ("trades_missing", "repaired", 4, 8),
        ("trades_missing", "repaired", 19, 21),
    ]
    assert "3 trades never arrived; fetched" in faults[0].detail
    rows = _table(tmp_path, db.scalars(select(OfFile)).all(), "trade")
    assert sorted(t["trade_id"] for t in rows) == list(range(1, flow.last_id + 1))
    assert {t["trade_id"] for t in rows if t["backfilled"]} == venue.lose


async def test_a_history_that_does_not_answer_leaves_them_lost():
    venue = Venue(lose={5}, history=True)
    venue.refuse = 99
    collector = _collector(venue)
    await _run(collector, lambda: len(venue.asked) == 3 and collector.flow.count > 300)
    assert len(venue.asked) == 3 and collector.flow.missing == 1
    assert [e.state for e in collector.quality.events] == ["lost"]


async def test_a_new_recording_fetches_the_trades_since_the_last_one(
    session_factory, db, tmp_path, monkeypatch
):
    monkeypatch.setattr(recorder, "now_utc", lambda: datetime.fromtimestamp(BEGIN / 1000, UTC))
    first = Venue(history=True)
    collector = _collector(first)
    rec = _recorder(collector, session_factory, tmp_path)
    await _run(collector, lambda: collector.flow.count > 50, rec)
    await rec.finish("the server was stopped")
    ended = collector.flow.last_id

    second = Venue(begin=first.now + 90_000, history=True, first_trade=ended + 40)
    second.log = {
        n: TradePrint(n, 400_000, 10, None, "SELL", first.now + 1_000 * (n - ended), 0, "x")
        for n in range(ended + 1, ended + 40)
    }
    collector = _collector(second)
    rec = _recorder(collector, session_factory, tmp_path)
    await _run(collector, lambda: collector.backfilled == 39 and collector.flow.count > 80, rec)
    await rec.finish("done")

    # The minute both share is whole again: its trade numbers run on without a break.
    instrument = db.scalars(select(OfMinute.instrument_id)).first()
    end = second.now + MINUTE
    bars = list(history.footprint(db, instrument, BEGIN, end, MINUTE, 1, 3, 0))
    assert sum(b.foot.bar.trades for b in bars) == collector.flow.last_id
    assert [b.complete for b in bars] == [False] + [True] * (len(bars) - 2) + [False]
    # Neither the first nor the last can be proven whole: nothing says what came before or after.
    rows = history.trades(db, tmp_path, instrument, BEGIN, end, 10_000)
    assert [t.trade_id for t in rows.trades] == list(range(1, collector.flow.last_id + 1))
    assert rows.backfilled == set(range(ended + 1, ended + 40))


def test_a_hole_too_long_to_fetch_begins_a_new_count():
    def trade(number: int) -> TradePrint:
        return TradePrint(number, 100, 1, None, "BUY", 5_000, 5_000, "x")

    near, far, back = TradeFlow(), TradeFlow(), TradeFlow()
    for flow, number in ((near, 16), (far, 17), (back, 3)):
        flow.resume(10, 1_000, most=5)
        assert flow.add(trade(number))
    assert (near.missing, near.holes[0].start_ms) == (5, 1_000)
    assert far.missing == back.missing == 0


# --- reading back ---------------------------------------------------------------------------------


def _session(db, number: int, **more) -> OfRecording:
    instrument = recorder.instrument_row(db, MOCK_INSTRUMENT, now_utc())
    more = {"started_at": now_utc(), "status": "ended", "format_version": 1, **more}
    row = OfRecording(id=f"s{number}", instrument_id=instrument.id, **more)
    db.add(row)
    db.flush()
    return row


def _minute(session, minute: int, first: int, last: int, trades: int | None = None, price=100):
    count = last - first + 1 if trades is None else trades
    return OfMinute(
        instrument_id=session.instrument_id,
        session_id=session.id,
        start_ms=BEGIN + minute * MINUTE,
        **dict.fromkeys(("open", "high", "low", "close"), price),
        buy=count,
        sell=0,
        trades=count,
        first_id=first,
        last_id=last,
        levels=pack_levels({price: [count, 0]}),
    )


def test_a_stored_bar_is_whole_only_when_the_numbers_prove_it(db):
    one, two = _session(db, 1), _session(db, 2)
    db.add_all(
        [
            _minute(one, 0, 1, 5),
            _minute(one, 1, 6, 9),
            _minute(two, 1, 10, 12, price=103),  # the same minute, taken over by another session
            _minute(one, 4, 13, 20),
            _minute(one, 5, 21, 30, trades=8),  # two are missing inside
            _minute(one, 6, 31, 33),
            _minute(two, 6, 31, 32),  # the same trades again: the fuller one counts
            _minute(one, 9, 40, 41),
        ]
    )
    db.commit()

    def read(start, end, length=1):
        at = (BEGIN + start * MINUTE, BEGIN + end * MINUTE, length * MINUTE)
        return [
            ((b.foot.bar.start_ms - BEGIN) // MINUTE, b.foot.bar.trades, b.complete)
            for b in history.footprint(db, one.instrument_id, *at, 1, 3, 0)
        ]

    assert read(0, 10) == [
        (0, 5, False),  # nothing says what came before
        (1, 7, True),
        (2, 0, True),  # 12 is followed by 13: proven quiet
        (3, 0, True),
        (4, 8, True),
        (5, 8, False),
        (6, 3, False),  # 33 is followed by 40
        (9, 2, False),  # and 7 and 8 are unknown, so they are left out
    ]
    assert read(1, 2) == [(1, 7, True)]  # neighbours outside the range are still looked at
    assert read(0, 10, 5) == [(0, 20, False), (5, 13, False)]
    (bar,) = history.footprint(
        db, one.instrument_id, BEGIN + MINUTE, BEGIN + 2 * MINUTE, MINUTE, 1, 3, 0
    )
    assert [(r.row, r.buy) for r in bar.foot.rows] == [(100, 4), (103, 3)]


def test_clean_up_keeps_pinned_recordings(db, session_factory, tmp_path):
    now = datetime.fromtimestamp(BEGIN / 1000, UTC)
    today = BEGIN
    for number, pinned in ((1, False), (2, True)):
        session = _session(db, number, pinned=pinned)
        for days in (1, 10, 20, 400):
            at = today - days * DAY
            path = f"v/s/d/{number}-{days}.parquet"
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_bytes(b"x")
            numbers = dict.fromkeys(("first_id", "last_id", "rows", "bytes"), 1)
            db.add(
                OfFile(
                    session_id=session.id,
                    kind="trade",
                    path=path,
                    first_ms=at,
                    last_ms=at,
                    sha256="",
                    complete=True,
                    **numbers,
                )
            )
            key = {"instrument_id": session.instrument_id, "session_id": session.id}
            db.add(
                OfHeatmapMinute(**key, start_ms=at, known_seconds=60, seconds=b"s", summary=b"m")
            )
    db.commit()
    done = purge(session_factory, tmp_path, Keep(raw=14, heatmap=7, totals=365), now)
    assert done == {"files": 2, "seconds": 3, "minutes": 1}
    db.expire_all()
    left = sorted(p.stem for p in tmp_path.rglob("*.parquet"))
    assert left == ["1-1", "1-10", "2-1", "2-10", "2-20", "2-400"]
    assert sorted(f.path[6:-8] for f in db.scalars(select(OfFile))) == left
    heat = {
        (h.session_id, (today - h.start_ms) // DAY): h.seconds
        for h in db.scalars(select(OfHeatmapMinute))
    }
    assert heat == {("s1", 1): b"s", ("s1", 10): None, ("s1", 20): None} | {
        ("s2", d): b"s" for d in (1, 10, 20, 400)
    }
    kept = purge(session_factory, tmp_path, Keep(0, 0, 0), now + timedelta(days=9_000))
    assert kept == {"files": 0, "seconds": 0, "minutes": 0}


# --- routes ---------------------------------------------------------------------------------------

BASE = "/api/v1/orderflow"


@pytest.fixture
def server(monkeypatch, session_factory, tmp_path):
    from app.core.config import get_settings

    service = orderflow_service.OrderFlowService()
    service.sessions = session_factory
    monkeypatch.setattr(orderflow_service, "_service", service)
    monkeypatch.setattr(get_settings(), "orderflow_data_dir", str(tmp_path))
    monkeypatch.setattr(recorder, "FLUSH_SECONDS", 0.05)
    monkeypatch.setattr(recorder, "free_bytes", lambda _: 100 * GB)
    return service


def test_the_switch_belongs_to_the_owner_and_records_every_feed(server, client, db, auth_headers):
    from time import sleep

    member = User(email="m@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    other = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    assert client.get(f"{BASE}/recordings").status_code == 401
    for call in (client.post, client.post):
        assert call(f"{BASE}/recordings", headers=other).status_code == 403
        assert call(f"{BASE}/recordings/stop", headers=other).status_code == 403

    empty = client.get(f"{BASE}/recordings", headers=other).json()
    assert empty == {"on": False, "current": None, "recordings": []}
    with client:  # one event loop for all calls
        on = client.post(f"{BASE}/recordings", headers=auth_headers).json()
        assert on["on"] and on["current"] is None  # nothing runs yet
        client.post(f"{BASE}/feed/start", headers=auth_headers, json={"source": "mock"})
        for _ in range(100):
            sleep(0.05)
            now = client.get(f"{BASE}/recordings", headers=other).json()
            if now["recordings"] and now["current"]["rows"]["trade"] > 2:
                break
        assert now["current"]["status"] == "recording"
        assert client.get(f"{BASE}/feed", headers=other).json()["health"]["recording"] is True
        health = client.get(f"{BASE}/health", headers=other).json()
        assert health["recording"]["on"] and health["disk"]["state"] == "ok"
        assert health["keep_days"] == {"raw": 14, "heatmap": 7, "totals": 365}

        off = client.post(f"{BASE}/recordings/stop", headers=auth_headers).json()
        (row,) = off["recordings"]
        assert (off["on"], row["status"], row["simulated"]) == (False, "ended", True)
        assert row["files"] == 3 and row["trades"] > 2 and row["file_bytes"] > 0
        assert client.get(f"{BASE}/feed", headers=other).json()["health"]["recording"] is False
        client.post(f"{BASE}/feed/stop", headers=auth_headers)

    pin = f"{BASE}/recordings/{row['id']}/pin"
    assert client.put(pin, headers=other, json={"pinned": True}).status_code == 403
    assert client.put(pin, headers=auth_headers, json={"pinned": True}).json()["pinned"] is True
    assert client.get(f"{BASE}/recordings", headers=other).json()["recordings"][0]["pinned"]
    faults = client.get(f"{BASE}/recordings/{row['id']}/faults", headers=other).json()
    assert faults == {"id": row["id"], "faults": []}
    assert client.get(f"{BASE}/recordings/nope/faults", headers=other).status_code == 404


def test_no_recording_begins_on_a_nearly_full_disk(server, client, auth_headers, monkeypatch):
    monkeypatch.setattr(
        "app.api.orderflow_history.storage",
        lambda limits: {"state": "stop", "free_bytes": 3 * GB, "stop_below_bytes": 5 * GB},
    )
    answer = client.post(f"{BASE}/recordings", headers=auth_headers)
    assert answer.status_code == 422 and "only 3.0 GB" in answer.text
    assert server.recording is False


async def test_stored_data_is_read_back_as_text(server, client, db, auth_headers, tmp_path):
    venue = Venue()
    collector = _collector(venue)
    rec = _recorder(collector, server.sessions, tmp_path / "raw")
    await _run(collector, lambda: venue.now > BEGIN + 3 * MINUTE + 1_000, rec)
    await rec.finish("done")
    base = f"{BASE}/instruments/{MOCK_INSTRUMENT.instrument_id}/history"

    def read(kind, **params):
        params = {"from": _at(0), "to": _at(4), **params}
        return client.get(f"{base}/{kind}", params=params, headers=auth_headers)

    assert read("footprint", row=7).status_code == read("heatmap", seconds=5).status_code == 422
    assert read("footprint", row="x").status_code == 422
    assert len(read("footprint", row=100, interval="5m").json()["bars"]) == 1
    feet = read("footprint").json()
    assert (feet["mode"], feet["simulated"], feet["row"]) == ("HISTORICAL", True, "0.10")
    assert [b["complete"] for b in feet["bars"]] == [False, True, True, False]
    for bar in feet["bars"]:
        for side in ("buy", "sell"):
            total = sum(round(float(r[side]) * 1000) for r in bar["rows"])
            assert total == round(float(bar[side]) * 1000)

    live = {c.start_ms: c for c in collector.heat.columns}
    by_second = read("heatmap", seconds=1).json()["columns"]
    assert [c["t"] for c in by_second] == sorted(live)
    assert by_second[5]["bid"] == live[by_second[5]["t"]].sample.bid
    by_minute = read("heatmap", value="largest").json()
    assert by_minute["columns"][1]["known_seconds"] == 60 and by_minute["next_from"] is None

    page = read("trades", limit=100).json()
    assert len(page["trades"]) == 100 and page["next_after"] == 100
    rest = read("trades", limit=2000, after=100).json()
    assert rest["trades"][0]["trade_id"] == 101 and rest["next_after"] is None
    assert len(rest["trades"]) + 100 == collector.flow.count

    assert read("trades", to="2026-12-25T00:00:00").status_code == 422  # no zone
    assert read("trades", to=_at(-1)).status_code == 422
    assert read("footprint", to=_at(3_000)).status_code == 422  # over a day
    unknown = client.get(
        f"{BASE}/instruments/x:Y/history/trades",
        params={"from": _at(0), "to": _at(1)},
        headers=auth_headers,
    )
    assert unknown.status_code == 404


def _at(minute: int) -> str:
    moment = datetime.fromtimestamp((BEGIN + minute * MINUTE) / 1000, UTC)
    return moment.isoformat().replace("+00:00", "Z")
