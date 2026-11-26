"""Feed, quote book, option fills, and rate limits (D65, D77, D83). No socket."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.data.adapters.broker import CompositeLimiter, SlidingWindowLimiter
from app.live.fake_feed import FakeFeedTransport
from app.live.feed import (
    FlattradeFeed,
    backoff_seconds,
    parse_frame,
    subscription_key,
)
from app.live.fills import FillQuote, option_fill_price
from app.live.quotes import QuoteBook, QuoteRules

T0 = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)  # 09:30 IST
RULES = QuoteRules()


def _feed(
    *,
    transport: FakeFeedTransport | None = None,
    creds: tuple[str, str] | None = ("UCC1", "TOK"),
    quotes: QuoteBook | None = None,
    stale_seconds: int = 10,
    on_applied=None,
    on_token_expired=lambda: None,
) -> FlattradeFeed:
    book = quotes or QuoteBook()
    return FlattradeFeed(
        url="wss://feed.test/",
        credentials=lambda: creds,
        transport_factory=lambda: transport or FakeFeedTransport([]),
        quotes=book,
        clock=lambda: T0,
        stale_seconds=stale_seconds,
        on_token_expired=on_token_expired,
        on_applied=on_applied,
    )


def test_frames_are_parsed_by_kind_and_errors_are_flagged():
    assert parse_frame('{"t":"ak","s":"Ok"}').kind == "ak"
    assert parse_frame('{"t":"tf","e":"NFO","tk":"35001","lp":"100"}').token == "35001"
    assert parse_frame("not json").kind == "invalid"
    assert parse_frame("[1,2]").kind == "invalid"
    error = parse_frame('{"t":"ak","s":"Not_Ok","emsg":"Session Expired : x"}')
    assert error.error.startswith("Session Expired")


def test_backoff_doubles_and_is_capped_without_jitter():
    assert [backoff_seconds(n) for n in range(8)] == [1, 2, 4, 8, 16, 32, 60, 60]


def test_zero_prices_are_no_quote_and_partial_updates_keep_old_values():
    book = QuoteBook()
    feed = _feed(quotes=book)
    feed.on_frame(
        '{"t":"tk","e":"NFO","tk":"35001","lp":"100.25","bp1":"100.20","sp1":"100.30",'
        '"bq1":"10","sq1":"12","v":"5000","ft":"26-11-2026 09:30:00"}',
        T0,
    )
    quote = book.get("NFO", "35001")
    assert quote.ltp == Decimal("100.25")
    assert quote.exchange_ts == datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
    feed.on_frame('{"t":"tf","e":"NFO","tk":"35001","sp1":"0.00"}', T0 + timedelta(seconds=1))
    assert book.get("NFO", "35001").ask is None  # zero means no offer
    assert book.get("NFO", "35001").bid == Decimal("100.20")  # absent field is unchanged


def test_quote_age_is_measured_from_receipt():
    book = QuoteBook()
    feed = _feed(quotes=book)
    feed.on_frame('{"t":"tf","e":"NFO","tk":"35001","lp":"100"}', T0)
    assert book.age_seconds("NFO", "35001", T0 + timedelta(seconds=7)) == 7.0
    assert book.age_seconds("NFO", "missing", T0) is None


def test_every_received_frame_refreshes_the_feed_clock_and_staleness_is_per_limit():
    feed = _feed(stale_seconds=10)
    assert feed.is_stale(T0)  # not connected yet
    feed.state = "CONNECTED"
    feed.on_frame('{"t":"hk"}', T0)
    assert not feed.is_stale(T0 + timedelta(seconds=10))
    assert feed.is_stale(T0 + timedelta(seconds=11))


def test_error_frame_with_a_dead_session_halts_and_calls_back():
    called: list[bool] = []
    feed = _feed(on_token_expired=lambda: called.append(True))
    feed.state = "CONNECTED"
    feed.on_frame('{"t":"ak","s":"Not_Ok","emsg":"Invalid Session Key"}', T0)
    assert feed.state == "TOKEN_EXPIRED"
    assert called == [True]


def test_applied_quotes_reach_the_listener_only_for_quote_frames():
    applied: list[str] = []
    feed = _feed(on_applied=lambda q: applied.append(q.token))
    feed.on_frame('{"t":"ak","s":"Ok"}', T0)
    feed.on_frame('{"t":"tf","e":"NFO","tk":"35001","lp":"100"}', T0)
    assert applied == ["35001"]


def test_subscriptions_are_sent_as_touchline_and_depth_frames():
    feed = _feed()
    feed.subscribe([("NFO", "35002"), ("NFO", "35001")])
    feed.subscribe([("NSE", "26000")], depth=True)
    frames = [json.loads(f) for f in feed.subscribe_frames()]
    assert frames[0] == {"t": "t", "k": "NFO|35001#NFO|35002"}
    assert frames[1] == {"t": "d", "k": "NSE|26000"}
    feed.unsubscribe([("NFO", "35001")])
    assert subscription_key("NFO", "35001") not in feed.subscriptions


def test_connect_frame_carries_the_session_and_is_never_logged_by_the_feed():
    feed = _feed()
    frame = json.loads(feed.connect_frame("UCC1", "TOK-FEED"))
    assert frame == {
        "t": "a",
        "uid": "UCC1",
        "actid": "UCC1",
        "source": "API",
        "accesstoken": "TOK-FEED",
    }
    assert feed.last_error == ""


async def test_run_connects_subscribes_applies_quotes_and_stops_on_a_dropped_socket():
    stop = asyncio.Event()
    transport = FakeFeedTransport(
        [
            '{"t":"ak","s":"Ok"}',
            '{"t":"tf","e":"NFO","tk":"35001","lp":"101.5"}',
            ConnectionError(),
        ],
        on_exhausted=stop.set,
    )
    book = QuoteBook()
    feed = _feed(transport=transport, quotes=book)
    feed.subscribe([("NFO", "35001")])
    await asyncio.wait_for(feed.run(stop), timeout=5)
    assert transport.connected_to == "wss://feed.test/"
    assert json.loads(transport.sent[0])["accesstoken"] == "TOK"
    assert json.loads(transport.sent[1])["t"] == "t"
    assert book.get("NFO", "35001").ltp == Decimal("101.5")
    assert transport.closed
    assert feed.state == "STOPPED"


async def test_run_stops_when_the_session_expires_and_does_not_reconnect():
    stop = asyncio.Event()
    creds: dict[str, tuple[str, str] | None] = {"value": ("UCC1", "TOK")}
    transport = FakeFeedTransport(
        ['{"t":"ak","s":"Not_Ok","emsg":"Session Expired : x"}'],
        on_exhausted=stop.set,
    )

    def expire() -> None:
        creds["value"] = None

    feed = FlattradeFeed(
        url="wss://feed.test/",
        credentials=lambda: creds["value"],
        transport_factory=lambda: transport,
        quotes=QuoteBook(),
        clock=lambda: T0,
        stale_seconds=10,
        on_token_expired=lambda: (expire(), stop.set()),
    )
    await asyncio.wait_for(feed.run(stop), timeout=5)
    assert feed.state == "TOKEN_EXPIRED"
    assert len(transport.sent) == 1  # the connect frame only; nothing after expiry


async def test_heartbeat_is_sent_while_connected():
    stop = asyncio.Event()
    transport = FakeFeedTransport([])
    feed = FlattradeFeed(
        url="wss://feed.test/",
        credentials=lambda: ("UCC1", "TOK"),
        transport_factory=lambda: transport,
        quotes=QuoteBook(),
        clock=lambda: T0,
        stale_seconds=10,
        heartbeat_seconds=0.01,
    )
    task = asyncio.create_task(feed._heartbeat(transport, stop))
    await asyncio.sleep(0.05)
    stop.set()
    await task
    assert '{"t": "h"}' in transport.sent or '{"t":"h"}' in transport.sent


def test_touchline_limit_is_a_quality_gate_and_option_fills_use_ask_for_buys_and_bid_for_sells():
    quote = FillQuote(bid=Decimal("100.00"), ask=Decimal("100.40"), quote_at=T0)
    fill_ts = T0 + timedelta(seconds=20)
    assert option_fill_price(quote, "BUY", fill_ts, RULES, Decimal("0.05")) == (
        Decimal("100.40"),
        None,
    )
    assert option_fill_price(quote, "SELL", fill_ts, RULES, Decimal("0.05")) == (
        Decimal("100.00"),
        None,
    )


def test_stale_one_sided_missing_and_wide_quotes_are_refused():
    tick = Decimal("0.05")
    fill_ts = T0 + timedelta(seconds=120)
    stale = FillQuote(bid=Decimal("100"), ask=Decimal("100.1"), quote_at=T0)
    price, reason = option_fill_price(stale, "BUY", fill_ts, RULES, tick)
    assert price is None and "old" in reason
    one_sided = FillQuote(bid=None, ask=Decimal("100.1"), quote_at=T0)
    assert option_fill_price(one_sided, "BUY", T0, RULES, tick)[0] is None
    wide = FillQuote(bid=Decimal("90"), ask=Decimal("110"), quote_at=T0)
    price, reason = option_fill_price(wide, "SELL", T0, RULES, tick)
    assert price is None and "wider" in reason
    assert option_fill_price(None, "BUY", T0, RULES, tick)[0] is None


def test_spread_limit_is_the_larger_of_two_percent_and_two_ticks():
    assert RULES.spread_limit(Decimal("100"), Decimal("100"), Decimal("0.05")) == Decimal("2")
    assert RULES.spread_limit(Decimal("5"), Decimal("5"), Decimal("0.05")) == Decimal("0.10")
    assert RULES.spread_ok(Decimal("100"), Decimal("101.5"), Decimal("0.05"))
    assert not RULES.spread_ok(Decimal("100"), Decimal("103"), Decimal("0.05"))


def test_per_minute_window_blocks_the_call_after_the_cap_until_the_window_clears():
    now = {"t": 0.0}
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now["t"] += seconds

    limiter = SlidingWindowLimiter(3, 60.0, clock=lambda: now["t"], sleep=sleep)
    for _ in range(3):
        limiter.acquire()
    assert sleeps == []
    limiter.acquire()
    assert sleeps == [60.0]


def test_composite_limiter_applies_both_the_second_and_the_minute_caps():
    now = {"t": 0.0}
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now["t"] += seconds

    limiter = CompositeLimiter(
        per_second=1000.0, per_minute=2, clock=lambda: now["t"], sleep=sleep
    )
    limiter.acquire()
    limiter.acquire()
    limiter.acquire()
    assert sleeps and sleeps[-1] == pytest.approx(60.0, abs=0.01)
