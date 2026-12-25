"""C-4 market depth and C-5 tick recorder and order flow. Spec docs/16 sections 9 and 10."""

from __future__ import annotations

import asyncio
import json
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.security import create_access_token
from app.db.models import Instrument, MarketTick, TickRecording, User
from app.live import runtime as live_runtime
from app.live import tick_recorder
from app.live.depth import PULL_EVERY_SECONDS, DepthSubscriptions
from app.live.errors import TokenMissing
from app.live.feed import FlattradeFeed, Frame
from app.live.quote_subscriptions import get_quote_subscription_manager
from app.live.quotes import Quote, QuoteBook
from app.live.tick_recorder import GAP_SECONDS, TickRecorder, classify, purge_old_ticks
from app.market.orderflow import order_flow, row_size

# Monday 28 Dec 2026, 10:00 IST: inside the cash session.
NOW = datetime(2026, 12, 28, 4, 30, tzinfo=UTC)
KEY = ("NFO", "35001")


def _frame(kind: str, **data: str) -> Frame:
    return Frame(kind=kind, exchange=KEY[0], token=KEY[1], data=data)


def _future(db: Session, symbol: str = "NIFTY26DECFUT", token: str | None = "35001") -> Instrument:
    inst = Instrument(
        symbol=symbol,
        exchange="NSE",
        segment="FUT",
        name=symbol,
        instrument_token=token,
        tick_size=Decimal("0.05"),
    )
    db.add(inst)
    db.commit()
    return inst


# --- C-4: five levels in the quote book


def test_a_depth_frame_fills_five_levels_and_a_later_update_changes_only_what_it_names():
    book = QuoteBook()
    full = {"lp": "100.05", "tbq": "900", "tsq": "700", "ltq": "75"}
    for level in range(1, 6):
        full[f"bp{level}"] = str(Decimal("100.00") - Decimal("0.05") * (level - 1))
        full[f"bq{level}"] = str(100 * level)
        full[f"bo{level}"] = str(level)
        full[f"sp{level}"] = str(Decimal("100.10") + Decimal("0.05") * (level - 1))
        full[f"sq{level}"] = str(50 * level)
    book.apply(_frame("dk", **full), NOW)
    quote = book.get(*KEY)
    assert quote is not None and quote.depth_at == NOW
    assert [str(level.price) for level in quote.bids] == [
        "100.00",
        "99.95",
        "99.90",
        "99.85",
        "99.80",
    ]
    assert quote.asks[4].price == Decimal("100.30") and quote.asks[4].qty == Decimal("250")
    assert quote.bids[2].orders == Decimal("3")
    assert (quote.bid, quote.ask) == (Decimal("100.00"), Decimal("100.10"))
    assert (quote.total_bid_qty, quote.total_ask_qty, quote.last_qty) == (
        Decimal("900"),
        Decimal("700"),
        Decimal("75"),
    )
    later = NOW + timedelta(seconds=1)
    book.apply(_frame("df", bq2="5", sp5="0"), later)
    assert quote.bids[1].qty == Decimal("5") and quote.bids[1].price == Decimal("99.95")
    assert quote.asks[4].price is None  # the broker sends zero for an empty level
    assert quote.bids[0].qty == Decimal("100") and quote.depth_at == later


def test_a_touchline_update_moves_level_one_and_is_not_a_fresh_book():
    book = QuoteBook()
    book.apply(_frame("tf", lp="10", bp1="9.95", bq1="40", sp1="10.05", sq1="60"), NOW)
    quote = book.get(*KEY)
    assert quote is not None and quote.depth_at is None
    assert quote.bids[0].price == Decimal("9.95") and quote.asks[0].qty == Decimal("60")
    # The REST quote arrives as a touchline frame and carries all five levels.
    book.apply(_frame("tf", bp2="9.90", bq2="10"), NOW)
    assert quote.depth_at == NOW


def test_the_feed_stops_a_book_and_keeps_its_quotes():
    feed = FlattradeFeed(
        url="wss://example.invalid",
        credentials=lambda: None,
        transport_factory=lambda: None,  # type: ignore[arg-type,return-value]
        quotes=QuoteBook(),
        clock=lambda: NOW,
        stale_seconds=10,
    )
    feed.subscribe([KEY])
    feed.subscribe([KEY], depth=True)
    assert [json.loads(f)["t"] for f in feed.subscribe_frames()] == ["t", "d"]
    feed.state = "CONNECTED"
    feed.unsubscribe_depth([KEY])
    assert [json.loads(f) for f in feed.drain_frames()] == [{"t": "ud", "k": "NFO|35001"}]
    assert feed.depth == set() and feed.subscriptions == {"NFO|35001"}


class _Feed:
    state = "CONNECTED"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[tuple[str, str]]]] = []

    def subscribe(self, keys, *, depth: bool = False) -> None:
        self.calls.append(("d" if depth else "t", list(keys)))

    def unsubscribe_depth(self, keys) -> None:
        self.calls.append(("ud", list(keys)))


def test_only_the_books_looked_at_last_keep_streaming():
    feed = _Feed()
    books = DepthSubscriptions(2, feed)
    assert books.view("NFO", "1") == [] and books.view("NFO", "2") == []
    books.view("NFO", "1")  # looked at again: now the newest
    assert books.view("NFO", "3") == [("NFO", "2")]
    assert books.viewed() == [("NFO", "1"), ("NFO", "3")]
    assert ("ud", [("NFO", "2")]) in feed.calls
    assert books.may_pull("NFO", "1", NOW) is True
    assert books.may_pull("NFO", "1", NOW + timedelta(seconds=PULL_EVERY_SECONDS - 1)) is False
    assert books.may_pull("NFO", "1", NOW + timedelta(seconds=PULL_EVERY_SECONDS)) is True


# --- C-5: the tick recorder


@pytest.mark.parametrize(
    ("price", "prev_price", "bid", "ask", "prev_side", "side"),
    [
        ("100.10", "100.05", "100.00", "100.10", "S", "B"),  # met the ask
        ("100.00", "100.05", "100.00", "100.10", "B", "S"),  # met the bid
        ("100.06", "100.05", "100.00", "100.10", "S", "B"),  # inside the spread, price up
        ("100.04", "100.05", "100.00", "100.10", "B", "S"),  # inside the spread, price down
        ("100.05", "100.05", "100.00", "100.10", "S", "S"),  # unchanged: keeps the last side
        ("100.05", None, None, None, "N", "N"),  # nothing to compare with
    ],
)
def test_classify(price, prev_price, bid, ask, prev_side, side):
    d = lambda v: None if v is None else Decimal(v)  # noqa: E731
    assert classify(Decimal(price), d(prev_price), d(bid), d(ask), prev_side) == side


def _quote(at: datetime, ltp: str, volume: str, bid: str = "100.00", ask: str = "100.10") -> Quote:
    return Quote(
        *KEY,
        received_at=at,
        ltp=Decimal(ltp),
        bid=Decimal(bid),
        ask=Decimal(ask),
        volume=Decimal(volume),
    )


def test_the_recorder_stores_volume_growth_against_the_quotes_before_it(db: Session):
    inst = _future(db)
    recorder = TickRecorder()
    recorder.on_quote(_quote(NOW, "100.05", "1000"))  # not recorded yet: ignored
    recorder.set_targets({KEY: inst.id})
    recorder.on_quote(_quote(NOW, "100.05", "1000"))  # first sight: the starting volume
    recorder.on_quote(_quote(NOW + timedelta(seconds=1), "100.10", "1150"))  # at the ask
    recorder.on_quote(_quote(NOW + timedelta(seconds=2), "100.10", "1150", bid="100.05"))  # quote
    # The trade met the bid that stood before this update, even though the update moved it.
    recorder.on_quote(
        _quote(NOW + timedelta(seconds=3), "100.05", "1200", bid="99.95", ask="100.05")
    )
    recorder.on_quote(_quote(NOW + timedelta(seconds=4), "100.05", "40"))  # a new day's counter
    assert recorder.flush(db) == 2
    rows = db.execute(
        select(MarketTick.price, MarketTick.qty, MarketTick.side, MarketTick.bid, MarketTick.ask)
        .where(MarketTick.instrument_id == inst.id)
        .order_by(MarketTick.id)
    ).all()
    assert [(str(p), q, s) for p, q, s, _, _ in rows] == [
        ("100.100000", 150, "B"),
        ("100.050000", 50, "S"),
    ]
    assert (rows[1].bid, rows[1].ask) == (Decimal("100.05"), Decimal("100.10"))
    assert recorder.flush(db) == 0 and recorder.status()["recorded"] == 2


def test_the_recorder_skips_a_feed_gap_and_anything_outside_the_session(db: Session):
    inst = _future(db)
    recorder = TickRecorder()
    recorder.set_targets({KEY: inst.id})
    recorder.on_quote(_quote(NOW, "100.05", "1000"))
    late = NOW + timedelta(seconds=GAP_SECONDS + 1)
    recorder.on_quote(_quote(late, "101.00", "9000"))  # the feed was away: no time for this volume
    recorder.on_quote(_quote(late + timedelta(seconds=1), "101.05", "9010", ask="101.05"))
    evening = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)  # 17:30 IST
    recorder.on_quote(_quote(evening, "101.05", "9010"))
    recorder.on_quote(_quote(evening + timedelta(seconds=1), "101.10", "9500"))
    assert [(r["qty"], r["side"]) for r in recorder.drain()] == [(10, "B")]
    assert recorder.gaps == 2  # the outage, and the quiet hours before the evening update
    recorder.set_targets({})
    recorder.on_quote(_quote(evening, "1", "99999"))
    assert recorder.drain() == []


def test_a_quiet_contract_keeps_its_trade_while_the_feed_stays_alive(db: Session):
    inst = _future(db)
    recorder = TickRecorder()
    recorder.set_targets({KEY: inst.id})
    recorder.on_quote(_quote(NOW, "100.05", "1000"))
    # Other instruments keep streaming for two minutes; this one says nothing.
    for seconds in range(10, 121, 10):
        other = _quote(NOW + timedelta(seconds=seconds), "50", "1")
        other.token = "99999"
        recorder.on_quote(other)
    recorder.on_quote(_quote(NOW + timedelta(seconds=121), "100.10", "1075"))
    assert [r["qty"] for r in recorder.drain()] == [75]
    assert recorder.gaps == 0


def test_a_failed_write_keeps_the_prints_for_the_next_flush(db: Session):
    inst = _future(db)
    recorder = TickRecorder()
    recorder.set_targets({KEY: inst.id})
    recorder.on_quote(_quote(NOW, "100.05", "1000"))
    recorder.on_quote(_quote(NOW + timedelta(seconds=1), "100.10", "1075"))

    def fail(*args, **kwargs):
        raise RuntimeError("database away")

    broken = SimpleNamespace(execute=fail, commit=fail, rollback=lambda: None)
    with pytest.raises(RuntimeError):
        recorder.flush(broken)
    assert recorder.flush(db) == 1
    assert db.scalar(select(func.sum(MarketTick.qty))) == 75


def test_old_prints_are_deleted_by_ist_day_and_zero_keeps_everything(db: Session):
    inst = _future(db)
    midnight = datetime(2026, 11, 27, 18, 30, tzinfo=UTC)  # 28 Nov 00:00 IST, 30 days before NOW
    for at in (midnight - timedelta(seconds=1), midnight, NOW):
        db.add(MarketTick(instrument_id=inst.id, ts_utc=at, price=Decimal("1"), qty=1, side="B"))
    db.commit()
    assert purge_old_ticks(db, 0, NOW) == 0
    assert purge_old_ticks(db, 30, NOW) == 1  # only the print of the day before the oldest kept day
    assert db.scalar(select(func.count(MarketTick.id))) == 2


def test_the_recorder_says_when_it_cannot_stream_and_cleans_up_once_a_day(db: Session, monkeypatch):
    inst = _future(db)
    db.add(TickRecording(instrument_id=inst.id))
    db.add(
        MarketTick(
            instrument_id=inst.id,
            ts_utc=datetime(2020, 1, 1, tzinfo=UTC),
            price=Decimal("1"),
            qty=1,
            side="B",
        )
    )
    db.commit()
    feed = SimpleNamespace()
    runtime = SimpleNamespace(
        stack=SimpleNamespace(exchange_of=lambda _: "NFO"),
        settings=SimpleNamespace(live_max_subscriptions=1, tick_keep_days=30),
        feed=feed,
    )
    monkeypatch.setattr(live_runtime, "get_runtime", lambda: runtime)
    get_quote_subscription_manager(1, feed).hold("a screen", [("NSE", "1")])  # the only slot
    recorder = TickRecorder()
    monkeypatch.setattr(tick_recorder, "_recorder", recorder)

    async def once() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(tick_recorder.run_tick_log(stop, lambda: nullcontext(db)))
        await asyncio.sleep(0.2)
        stop.set()
        await task

    asyncio.run(once())
    assert recorder.status()["not_streaming"] == 1
    assert recorder.status()["last_error"] == ""
    assert db.scalar(select(func.count(MarketTick.id))) == 0


# --- C-5: order flow from the ticks


def _tick(db: Session, inst: Instrument, minute: int, price: str, qty: int, side: str) -> None:
    at = datetime(2026, 12, 28, 3, 45, tzinfo=UTC) + timedelta(minutes=minute)  # 09:15 IST + n
    db.add(MarketTick(instrument_id=inst.id, ts_utc=at, price=Decimal(price), qty=qty, side=side))


def test_order_flow_bars_delta_footprint_profile_and_tape(db: Session):
    inst = _future(db)
    _tick(db, inst, 0, "100.00", 100, "B")
    _tick(db, inst, 1, "100.05", 60, "S")
    _tick(db, inst, 4, "100.05", 40, "B")
    _tick(db, inst, 5, "100.10", 30, "S")  # second 5-minute bar
    _tick(db, inst, 6, "100.10", 10, "N")  # counted in volume, on neither side
    _tick(db, inst, 24 * 60, "500.00", 999, "B")  # the next day
    db.commit()
    flow = order_flow(db, inst, day=date(2026, 12, 28), bucket=5)
    assert flow["dates"] == ["2026-12-29", "2026-12-28"] and flow["recording"] is False
    assert flow["row_size"] == "0.05"
    assert flow["summary"] == {
        "ticks": 5,
        "volume": 240,
        "buy": 140,
        "sell": 90,
        "unknown": 10,
        "delta": 50,
        "first": "2026-12-28T03:45:00+00:00",
        "last": "2026-12-28T03:51:00+00:00",
    }
    first, second = flow["bars"]
    assert first["time"] == "2026-12-28T03:45:00+00:00"
    assert (first["open"], first["high"], first["low"], first["close"]) == (
        "100.00",
        "100.05",
        "100.00",
        "100.05",
    )
    assert (first["buy"], first["sell"], first["delta"], first["cum_delta"]) == (140, 60, 80, 80)
    assert first["levels"] == [
        {"price": "100.05", "buy": 40, "sell": 60},
        {"price": "100.00", "buy": 100, "sell": 0},
    ]
    assert first["poc"] in ("100.05", "100.00")
    assert (second["volume"], second["delta"], second["cum_delta"]) == (40, -30, 50)
    assert flow["profile"][0] == {"price": "100.10", "buy": 0, "sell": 30}
    assert flow["tape"][0] == {
        "time": "2026-12-28T03:51:00+00:00",
        "price": "100.10",
        "qty": 10,
        "side": "N",
    }
    latest = order_flow(db, inst)  # no date: the newest day that has ticks
    assert latest["date"] == "2026-12-29" and latest["summary"]["volume"] == 999
    with pytest.raises(ValidationError, match="bucket must be one of"):
        order_flow(db, inst, bucket=7)


def test_order_flow_is_empty_without_ticks_and_rows_stay_readable(db: Session):
    flow = order_flow(db, _future(db))
    assert flow["date"] is None and flow["bars"] == [] and flow["summary"] is None
    tick = Decimal("0.05")
    assert row_size(Decimal("100"), Decimal("101"), tick) == Decimal("0.05")
    assert row_size(Decimal("100"), Decimal("110"), tick) == Decimal("0.50")
    assert row_size(Decimal("24000"), Decimal("24400"), tick) == Decimal("25.00")


# --- the API


def test_recordings_are_owner_only_capped_and_never_an_index(
    client: TestClient, db: Session, auth_headers: dict[str, str], monkeypatch
):
    monkeypatch.setattr(get_settings(), "tick_max_recordings", 1)
    future = _future(db)
    other = _future(db, "BANKNIFTY26DECFUT", "35002")
    untokened = _future(db, "OLDFUT", None)
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", instrument_token="26000")
    viewer = User(email="viewer@local", password_hash="x", role="member")
    db.add_all([index, viewer])
    db.commit()
    url = "/api/v1/market/tick-recordings"
    member = {"Authorization": f"Bearer {create_access_token(viewer.id)}"}
    assert client.post(url, json={"instrument_id": future.id}, headers=member).status_code == 403
    for inst, words in ((index, "an index is not traded"), (untokened, "no broker token")):
        refused = client.post(url, json={"instrument_id": inst.id}, headers=auth_headers)
        assert refused.status_code == 422 and words in refused.text
    added = client.post(url, json={"instrument_id": future.id}, headers=auth_headers)
    assert added.status_code == 200, added.text
    body = added.json()
    assert [r["symbol"] for r in body["recordings"]] == ["NIFTY26DECFUT"]
    assert (
        body["cap"] == 1 and body["feed_on"] is False and "LIVE_FEED_ENABLED" in body["feed_reason"]
    )
    again = client.post(url, json={"instrument_id": future.id}, headers=auth_headers)
    assert again.status_code == 200 and len(again.json()["recordings"]) == 1
    full = client.post(url, json={"instrument_id": other.id}, headers=auth_headers)
    assert full.status_code == 422 and "already recorded" in full.text
    assert len(client.get(url, headers=member).json()["recordings"]) == 1
    db.add(MarketTick(instrument_id=future.id, ts_utc=NOW, price=Decimal("1"), qty=5, side="B"))
    db.commit()
    assert client.delete(f"{url}/{future.id}", headers=member).status_code == 403
    gone = client.delete(f"{url}/{future.id}", headers=auth_headers)
    assert gone.json()["recordings"] == []
    assert db.scalar(select(func.count(MarketTick.id))) == 1  # stopping keeps the ticks
    flow = client.get(f"/api/v1/market/orderflow/{future.id}?bucket=1", headers=member)
    assert flow.status_code == 200 and flow.json()["summary"]["buy"] == 5
    assert client.get(f"/api/v1/market/orderflow/{index.id}", headers=member).status_code == 422
    assert client.get("/api/v1/market/orderflow/nope", headers=member).status_code == 404


def _runtime(monkeypatch, pull) -> tuple[QuoteBook, _Feed]:
    quotes, feed = QuoteBook(), _Feed()
    stack = SimpleNamespace(exchange_of=lambda inst: "NFO", pull_quote=pull)
    runtime = SimpleNamespace(settings=get_settings(), stack=stack, feed=feed, quotes=quotes)
    monkeypatch.setattr(live_runtime, "get_runtime", lambda: runtime)
    return quotes, feed


def test_depth_api_streams_the_book_and_says_when_there_is_none(
    client: TestClient, db: Session, auth_headers: dict[str, str], monkeypatch
):
    inst = _future(db)
    pulls: list[str] = []

    def no_session(exchange: str, token: str, now: datetime) -> None:
        pulls.append(token)
        raise TokenMissing()

    quotes, feed = _runtime(monkeypatch, no_session)
    url = f"/api/v1/market/depth/{inst.id}"
    empty = client.get(url, headers=auth_headers).json()
    assert empty["state"] == "empty" and "Reconnect Flattrade" in empty["reason"]
    assert empty["bids"] == [] and ("d", [KEY]) in feed.calls
    client.get(url, headers=auth_headers)
    assert pulls == ["35001"]  # the REST fallback is not repeated on every poll
    quotes.apply(
        _frame(
            "df", lp="100.05", bp1="100.00", bq1="75", bo1="3", sp1="100.10", sq1="50", tbq="900"
        ),
        datetime.now(UTC),
    )
    live = client.get(url, headers=auth_headers).json()
    assert live["state"] == "live" and live["reason"] == ""
    assert live["bids"] == [{"price": "100.00", "qty": "75", "orders": "3"}]
    assert live["asks"] == [{"price": "100.10", "qty": "50", "orders": None}]
    assert (live["ltp"], live["total_bid_qty"], live["total_ask_qty"]) == ("100.05", "900", None)
    quote = quotes.get(*KEY)
    assert quote is not None
    quote.depth_at = datetime.now(UTC) - timedelta(minutes=5)
    old = client.get(url, headers=auth_headers).json()
    assert old["state"] == "stale" and old["bids"] != []
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", instrument_token="26000")
    db.add(index)
    db.commit()
    assert client.get(f"/api/v1/market/depth/{index.id}", headers=auth_headers).status_code == 422
