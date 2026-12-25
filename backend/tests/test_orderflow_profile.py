"""Volume profile, value area, VWAP and developing point of control (OF-801, OF-802)."""

from __future__ import annotations

import random
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.db.models import OfMinute
from app.orderflow import service as orderflow_service
from app.orderflow.flow import DAY, HOUR, MINUTE, TradeFlow
from app.orderflow.footprint import Footprint
from app.orderflow.profile import Average, Minutes, Part, join, points, profile, value_area
from app.orderflow.types import TradePrint
from tests.test_orderflow_recorder import BEGIN, Venue, _collector, _recorder, _run

DAY0 = BEGIN - BEGIN % DAY


def _trade(number: int, at: int, price: int, qty: int, side: str = "BUY") -> TradePrint:
    return TradePrint(number, price, qty, qty, side, at, at, "test")  # type: ignore[arg-type]


def _parts(trades: list[TradePrint]) -> list[Part]:
    flow = TradeFlow()
    foot = Footprint(flow)
    for trade in trades:
        if flow.add(trade):
            foot.add(trade)
    return [Part(*copied) for copied in foot.copy(0, 1 << 62)]


def _random(count: int, begin: int, seed: int = 5) -> list[TradePrint]:
    pick, price, at, out = random.Random(seed), 364_000, begin, []
    for number in range(1, count + 1):
        price += pick.randint(-9, 9)
        at += pick.randint(0, 9_000)
        out.append(_trade(number, at, price, pick.randint(1, 5_000), pick.choice(("BUY", "SELL"))))
    return out


# --- known answers --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("volumes", "area"),
    [
        ({1: 10, 2: 20, 3: 40, 4: 20, 5: 10}, (2, 4)),
        ({7: 5}, (7, 7)),
        ({1: 100, 2: 1, 3: 1}, (1, 1)),
        ({1: 10, 2: 40, 3: 30}, (2, 3)),  # 70 of 80 is enough: 87%
        ({3: 30, 4: 40, 5: 30}, (4, 5)),  # exactly 70%; equal neighbours: the upper one
        ({1: 30, 4: 40, 6: 30}, (4, 6)),  # equal: the nearer one, and empty rows are passed over
        ({2: 30, 4: 40, 9: 30}, (2, 4)),
        ({}, None),
    ],
)
def test_the_value_area_grows_from_the_busiest_row(volumes, area):
    assert value_area(volumes) == area


def test_vwap_and_anchored_vwap():
    parts = _parts([_trade(1, DAY0, 100, 1), _trade(2, DAY0 + MINUTE, 103, 2, "SELL")])
    minutes = Minutes(parts, open_end=True)
    first, second = points(minutes, DAY0, DAY0 + 2 * MINUTE, MINUTE, 1, DAY0 + MINUTE)
    assert (first.vwap, first.anchored) == (Average(100, 1), None)
    assert second.vwap == Average(306, 3)  # 102
    assert second.anchored == Average(206, 2)  # 103


def test_the_developing_point_of_control_moves_with_the_volume():
    trades = [
        _trade(1, DAY0, 100, 5),
        _trade(2, DAY0 + MINUTE, 101, 6),
        _trade(3, DAY0 + 3 * MINUTE, 100, 2),
    ]
    found = points(Minutes(_parts(trades), True), DAY0, DAY0 + 4 * MINUTE, MINUTE, 1, None)
    assert [p.poc for p in found] == [100, 101, 101, 100]


def test_the_day_begins_again_at_midnight_utc_but_an_anchor_runs_on():
    trades = [_trade(1, DAY0 - MINUTE, 200, 4), _trade(2, DAY0, 100, 4)]
    before, after = points(
        Minutes(_parts(trades), True), DAY0 - MINUTE, DAY0 + MINUTE, MINUTE, 1, DAY0 - MINUTE
    )
    assert (before.vwap, before.poc) == (Average(800, 4), 200)
    assert (after.vwap, after.poc) == (Average(400, 4), 100)
    assert after.anchored == Average(1200, 8)


# --- sums, and no look-ahead ----------------------------------------------------------------------


def test_a_profile_is_the_sum_of_its_trades():
    trades = _random(3_000, DAY0 + HOUR)
    parts = _parts(trades)
    for size in (1, 10, 100):
        found = profile(parts, size)
        rows: dict[int, list[int]] = {}
        for t in trades:
            rows.setdefault(t.price // size, [0, 0])[t.aggressor == "SELL"] += t.qty
        assert found.rows == {row: tuple(both) for row, both in rows.items()}
        total = sum(t.qty for t in trades)
        assert found.bar.volume == total == sum(sum(both) for both in found.rows.values())
        assert found.average == Average(sum(t.price * t.qty for t in trades), total)
        low, high = found.value or (0, 0)
        inside = sum(sum(both) for row, both in found.rows.items() if low <= row <= high)
        assert found.poc is not None and low <= found.poc <= high and inside >= 0.7 * total


def test_every_point_is_what_was_known_at_its_end():
    trades = _random(1_200, DAY0 + HOUR)
    anchor = DAY0 + HOUR + 20 * MINUTE
    end = trades[-1].exchange_ts_ms + 1
    minutes = Minutes(_parts(trades), True)
    for interval in (MINUTE, 5 * MINUTE):
        whole = list(points(minutes, DAY0 + HOUR, end, interval, 10, anchor))
        for at in range(3, len(whole), 17):
            until = whole[at].bar.start_ms + interval
            seen = [t for t in trades if t.exchange_ts_ms < until]
            cut = list(
                points(Minutes(_parts(seen), True), DAY0 + HOUR, until, interval, 10, anchor)
            )
            assert cut == whole[: at + 1]
            day = profile(_parts(seen), 10)
            assert (whole[at].vwap, whole[at].poc) == (day.average, day.poc)


# --- what is missing ------------------------------------------------------------------------------


def test_a_stretch_is_whole_only_when_the_numbers_run_on():
    trades = [_trade(n, DAY0 + n * MINUTE, 100, 1) for n in (1, 2, 3, 5, 6, 8)]
    assert not Minutes([], True).whole(DAY0, DAY0 + HOUR)
    minutes = Minutes(_parts(trades), open_end=True)

    def whole(first: int, until: int) -> bool:
        return minutes.whole(DAY0 + first * MINUTE, DAY0 + until * MINUTE)

    assert not whole(1, 2)  # nothing proves what came before the first trade
    assert whole(2, 3)
    # Trade 4 is missing: it may have come in any minute from the third to the fifth.
    assert not any(whole(at, at + 1) for at in (3, 4, 5, 6, 7, 8)) and not whole(2, 9)
    assert whole(9, 60)
    assert not Minutes(_parts(trades), open_end=False).whole(DAY0 + 9 * MINUTE, DAY0 + HOUR)


def test_stored_minutes_come_before_the_ones_in_memory_and_none_counts_twice():
    trades = _random(400, DAY0 + HOUR)
    every = _parts(trades)
    # The store holds the run before the border, and the first trades of the run in memory.
    stored = _parts(trades[:200]) + _parts(trades[200:220])
    memory = _parts(trades[200:])
    joined = Minutes(join(stored, memory), True)
    assert profile(joined.parts, 1) == profile(every, 1)
    assert joined.whole(DAY0 + HOUR + MINUTE, trades[-1].exchange_ts_ms)


def test_a_copy_does_not_change_with_later_trades():
    flow = TradeFlow()
    foot = Footprint(flow)
    for number in (1, 2):
        foot.add(_trade(number, DAY0, 100, 1))
    ((bar, levels),) = foot.copy(DAY0, DAY0 + 1)
    assert foot.copy(DAY0, DAY0 + 1)[0][1] is levels  # nothing new: not copied again
    foot.add(_trade(3, DAY0, 100, 1))
    assert (bar.trades, levels) == (2, {100: (2, 0)})
    assert foot.copy(DAY0, DAY0 + 1)[0][1] == {100: (3, 0)}


# --- routes ---------------------------------------------------------------------------------------


class _Service:
    collector = None


async def test_after_a_restart_the_day_is_whole_again(
    session_factory, db, tmp_path, client, auth_headers, monkeypatch
):
    """Two runs of the feed: the first is only in the store, the second in memory and the store."""
    first = Venue(history=True)
    one = _collector(first)
    rec = _recorder(one, session_factory, tmp_path)
    await _run(one, lambda: first.now > BEGIN + 4 * MINUTE, rec)
    await rec.finish("the server was stopped")
    seen = [Part(*c) for c in one.footprint.copy(0, 1 << 62)]
    last = one.flow.last_id

    second = Venue(begin=first.now + 9_000, history=True, first_trade=last + 1, seed=3)
    two = _collector(second)
    rec = _recorder(two, session_factory, tmp_path)
    await _run(two, lambda: second.now > first.now + 4 * MINUTE, rec)
    await rec.finish("the feed was stopped")
    assert db.scalars(select(OfMinute)).first() is not None
    seen += [Part(*c) for c in two.footprint.copy(0, 1 << 62)]
    expected = profile(seen, 10)

    service = _Service()
    monkeypatch.setattr("app.api.orderflow_feed.get_service", lambda: service)
    base = f"/api/v1/orderflow/instruments/{two.instrument.instrument_id}"

    def read(path: str, status: int = 200) -> dict:
        got = client.get(f"{base}/{path}", headers=auth_headers)
        assert got.status_code == status, got.text
        return got.json()

    assert client.get(f"{base}/volume-profile").status_code == 401
    read("volume-profile", 404)  # no feed, and no range
    read("indicators", 404)
    span = f"from={_at(0)}&to={_at(20)}"
    stored = read(f"volume-profile?{span}&row=10")
    assert stored["mode"] == "HISTORICAL" and stored["simulated"] is True

    service.collector = two
    two._connected, two.flow._down = True, False  # it runs on
    live = read("volume-profile?row=10")  # today
    assert live["mode"] == "LIVE" and live["from"] == "2026-12-25T00:00:00.000+00:00"
    assert not live["complete"]  # the feed began in the middle of the day
    spec = two.instrument
    for got in (stored, live):
        assert got["volume"] == spec.qty_text(expected.bar.volume)
        assert [r["price"] for r in got["rows"]] == [
            spec.price_text(row * 10) for row in sorted(expected.rows)
        ]
        assert got["poc"] == spec.price_text(expected.poc * 10)
        assert got["val"] == spec.price_text(expected.value[0] * 10)
        assert got["vah"] == spec.price_text(expected.value[1] * 10 + 9)
        exact = expected.average.amount / expected.average.volume / 100
        assert float(got["vwap"]) == pytest.approx(exact, abs=0.0001)
    assert read(f"volume-profile?from={_at(1)}&row=10")["complete"]

    shown = read(f"indicators?interval=1m&row=10&anchor={_at(2)}")
    assert shown["mode"] == "LIVE" and shown["anchor"][:16] == _at(2)[:16]
    newest = shown["bars"][-1]
    assert newest["vwap"] == live["vwap"] and newest["poc"] == live["poc"]
    assert newest["forming"] and newest["anchored_complete"] and not newest["session_complete"]
    assert shown["bars"][0]["time"][:16] == _at(0)[:16]  # no empty bars before the first trade
    assert shown["bars"][0]["anchored"] is None

    for wrong in (
        f"volume-profile?from={_at(3)}&to={_at(1)}",
        "volume-profile?from=2026-12-24T00:00:00Z",
        "volume-profile?from=2026-12-25T10:00:00",
        "volume-profile?row=3",
        "indicators?interval=1s",
        "indicators?anchor=2026-12-20T00:00:00Z",
        "indicators?anchor=2026-12-27T00:00:00Z",
    ):
        read(wrong, 422)
    assert (
        client.get(
            "/api/v1/orderflow/instruments/x:Y/volume-profile?" + span, headers=auth_headers
        ).status_code
        == 404
    )
    monkeypatch.setattr("app.api.orderflow_profile.MAX_ROWS", 1)
    assert "larger price row" in str(read("volume-profile?row=1", 422))
    assert orderflow_service.get_service() is not service


def _at(minutes: int) -> str:
    moment = datetime.fromtimestamp(BEGIN / 1000 + minutes * 60, UTC)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")
