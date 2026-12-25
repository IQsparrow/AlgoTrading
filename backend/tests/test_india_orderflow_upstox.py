"""The Upstox provider against a mock API and a real local WebSocket server. No test reaches
Upstox, and the token is a made-up one."""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
from contextlib import AbstractAsyncContextManager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import websockets

from app.brokers.contract import BrokerCredentials
from app.brokers.upstox import UpstoxIntegration
from app.india_orderflow.events import BookPicture, Contract, FeedStatus, Tick
from app.india_orderflow.providers.base import (
    DepthMode,
    FeedError,
    RateLimited,
    Subscription,
    TokenEnded,
)
from app.india_orderflow.providers.upstox import (
    UPSTOX_PLUS,
    UPSTOX_STANDARD,
    UpstoxProvider,
    fetch_contract_rows,
)
from tests.broker_kit import assert_conforms
from tests.india_feed_kit import NIFTY, T0, assert_provider_conforms

TOKEN = "SAMPLE-ANALYTICS-TOKEN-0123456789"
CODE = "one-time-code-987"
ADDRESS = f"wss://feeds.upstox.com/market-data-feeder/v3/feeds?requestId=1&code={CODE}"
FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "india_orderflow" / "upstox_wire.json").read_text()
)
OPTION = Contract("NSE", "FO", "NIFTY", "CE", Decimal("0.05"), 75, date(2026, 12, 29), Decimal(24))
THIN = Contract("NSE", "FO", "NIFTY", "PE", Decimal("0.05"), 75, date(2026, 12, 29), Decimal(24))
FULL, D30 = UPSTOX_STANDARD.depth_modes[0], UPSTOX_PLUS.depth_modes[0]
SUBS = [
    Subscription(OPTION, "NSE_FO|45450", FULL),
    Subscription(NIFTY, "NSE_INDEX|Nifty 50", FULL),
]


def frame(name: str) -> bytes:
    return bytes.fromhex(FIXTURES[name])


def api(status: int = 200, body: Any = None, headers: dict[str, str] | None = None):
    """A mock of the authorize call; keeps the requests it saw."""
    seen: list[httpx.Request] = []
    answer = {"data": {"authorized_redirect_uri": ADDRESS}} if body is None else body

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=answer, headers=headers)

    return httpx.MockTransport(handle), seen


class Socket(AbstractAsyncContextManager):
    """Hands out frames, then raises `end` or waits for ever."""

    def __init__(self, *frames: Any, end: Exception | None = None) -> None:
        self.frames, self.end = list(frames), end
        self.sent: list[Any] = []
        self.addresses: list[str] = []
        self.closed = False

    def __call__(self, address: str) -> Socket:
        self.addresses.append(address)
        return self

    async def __aexit__(self, *_: Any) -> None:
        self.closed = True

    async def send(self, data: Any) -> None:
        self.sent.append(data)

    async def recv(self) -> Any:
        if self.frames:
            return self.frames.pop(0)
        if self.end is not None:
            raise self.end
        await asyncio.Event().wait()

    async def close(self) -> None:
        self.closed = True

    def requests(self) -> list[tuple[str, str | None, list[str]]]:
        assert all(isinstance(data, bytes) for data in self.sent), "Upstox wants binary frames"
        bodies = [json.loads(data) for data in self.sent]
        assert len({body["guid"] for body in bodies}) == len(bodies)
        return [
            (body["method"], body["data"].get("mode"), body["data"]["instrumentKeys"])
            for body in bodies
        ]


def build(socket: Any, transport: httpx.MockTransport | None = None, **more: Any) -> UpstoxProvider:
    return UpstoxProvider(
        TOKEN,
        now_ms=lambda: T0,
        connector=socket,
        transport=transport or api()[0],
        **more,
    )


async def drain(provider: UpstoxProvider) -> tuple[list[Any], FeedError]:
    """Every event until the connection fails, and how it failed."""
    events: list[Any] = []
    with pytest.raises(FeedError) as caught:
        async for event in provider.events():
            events.append(event)
    return events, caught.value


@pytest.mark.parametrize("plan", [UPSTOX_STANDARD, UPSTOX_PLUS])
def test_the_provider_clears_the_shared_bar(plan):
    assert_provider_conforms(build(Socket(), capabilities=plan))
    assert plan.flow_state == "NOT_YET_TESTED"  # no side is ever sent: never a verified figure
    assert plan.best_quality.value == "PROVIDER_AGGREGATED"


def test_the_connection_plugin_clears_the_broker_bar():
    assert_conforms(UpstoxIntegration(), {"access_token": TOKEN})
    plugin = UpstoxIntegration()
    short = BrokerCredentials(secrets={"access_token": "abc def"})
    assert "does not look complete" in plugin.check(short).message
    assert not plugin.check(short).ok
    saved = plugin.check(BrokerCredentials(secrets={"access_token": TOKEN}))
    assert (saved.ok, saved.live) == (True, False)  # no claim that Upstox was asked
    wrong = BrokerCredentials(secrets={"access_token": TOKEN}, config={"plan": "gold"})
    assert plugin.validate(wrong) == ["Upstox plan must be one of: standard, plus"]


async def test_a_session_subscribes_and_turns_messages_into_events():
    transport, seen = api()
    socket = Socket(frame("market_info"), frame("live_full"), end=OSError("gone"))
    provider = build(socket, transport)
    await provider.set_subscriptions(SUBS)
    events, _ = await drain(provider)

    assert str(seen[0].url) == "https://api.upstox.com/v3/feed/market-data-feed/authorize"
    assert seen[0].method == "GET"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert socket.addresses == [ADDRESS]
    assert socket.requests() == [("sub", "full", ["NSE_FO|45450", "NSE_INDEX|Nifty 50"])]

    status, *rest = events
    assert isinstance(status, FeedStatus) and status.market["NSE_FO"] == "NORMAL_OPEN"
    ticks = {event.contract_id: event for event in rest if isinstance(event, Tick)}
    option = ticks[OPTION.id]
    assert (option.last_price, option.last_qty, option.day_volume) == (4275, 150, 779625)
    assert (option.exchange_ms, option.received_ms) == (1740727891235, T0)
    assert (option.open_interest, option.average_price) == (210000, Decimal("272.9"))
    assert (option.total_buy_qty, option.total_sell_qty) == (46050, 41850)
    index = ticks[NIFTY.id]
    assert (index.last_price, index.day_volume, index.last_qty) == (2412345, None, None)
    books = [event for event in rest if isinstance(event, BookPicture)]
    assert [book.contract_id for book in books] == [OPTION.id]  # an index has no book
    assert (books[0].bids[0].price, books[0].bids[0].qty) == (4269, 75)
    assert (books[0].asks[4].price, books[0].asks[4].qty) == (4282, 529)
    assert (books[0].levels_sent, books[0].exchange_ms) == (5, 1740727891739)
    assert books[0].bids[0].orders is None and books[0].sequence is None

    health = provider.status()
    assert (health.connected, health.messages, health.invalid) == (False, 2, 0)
    assert health.unknown_keys == 1  # the message also held a stock nobody asked for
    assert health.modes_seen == {"full_d5"}


async def test_zeros_are_not_sent_and_empty_slots_are_not_levels():
    socket = Socket(frame("thin_book"), frame("no_depth"), end=OSError())
    provider = build(socket)
    await provider.set_subscriptions([Subscription(THIN, "NSE_FO|70001", FULL), SUBS[0]])
    events, _ = await drain(provider)
    thin, book, later = events
    assert (thin.last_price, thin.last_qty, thin.day_volume) == (None, None, None)
    assert (len(book.bids), len(book.asks), book.levels_sent) == (2, 1, 2)
    assert isinstance(later, Tick)  # no depth part: no book event, so the old book is not wiped
    assert (later.last_price, later.day_volume, later.open_interest) == (4276, 779700, None)


async def test_one_bad_contract_does_not_cost_the_others_their_update():
    coarse = Contract("NSE", "FO", "NIFTY", "FUT", Decimal("0.1"), 75, date(2026, 12, 29))
    socket = Socket(b"\xff\xff", "text", frame("live_full"), end=OSError())
    provider = build(socket)
    await provider.set_subscriptions([Subscription(coarse, "NSE_FO|45450", FULL), SUBS[1]])
    events, _ = await drain(provider)
    assert [event.contract_id for event in events] == [NIFTY.id]
    health = provider.status()
    assert health.invalid == 3
    assert "not a multiple of 0.1" in health.problems[-1]


async def test_the_list_can_change_on_an_open_connection():
    socket = Socket(frame("market_info"))
    provider = build(socket, capabilities=UPSTOX_PLUS)
    await provider.set_subscriptions(SUBS)
    stream = provider.events()
    await anext(stream)
    socket.sent.clear()
    await provider.set_subscriptions(
        [Subscription(OPTION, "NSE_FO|45450", D30), Subscription(THIN, "NSE_FO|70001", FULL)]
    )
    assert socket.requests() == [
        ("unsub", None, ["NSE_INDEX|Nifty 50"]),
        ("sub", "full", ["NSE_FO|70001"]),
        ("change_mode", "full_d30", ["NSE_FO|45450"]),
    ]
    await provider.close()
    assert socket.closed
    await stream.aclose()


async def test_a_long_list_goes_out_in_parts():
    socket = Socket(end=OSError())
    provider = build(socket)
    many = [Subscription(OPTION, f"NSE_FO|{n}", FULL) for n in range(230)]
    await provider.set_subscriptions(many)
    await drain(provider)
    parts = [keys for _, _, keys in socket.requests()]
    assert [len(keys) for keys in parts] == [100, 100, 30]
    assert [key for keys in parts for key in keys] == [sub.key for sub in many]


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_token_is_named_and_the_feed_is_not_opened(status: int):
    socket = Socket()
    provider = build(socket, api(status, {"errors": [{"errorCode": "UDAPI100050"}]})[0])
    _, error = await drain(provider)
    assert isinstance(error, TokenEnded) and "Developer Apps" in str(error)
    assert socket.addresses == []


async def test_other_refusals_are_named_without_upstoxs_free_text():
    limited = api(429, {}, {"retry-after": "7"})[0]
    _, error = await drain(build(Socket(), limited))
    assert isinstance(error, RateLimited) and error.retry_after == 7
    odd = {"errors": [{"errorCode": "UDAPI10005", "message": f"token {TOKEN} is odd"}]}
    _, error = await drain(build(Socket(), api(500, odd)[0]))
    assert str(error) == "Upstox answered HTTP 500 (UDAPI10005)"
    _, error = await drain(build(Socket(), api(500, {"errors": [{"errorCode": TOKEN}]})[0]))
    assert str(error) == "Upstox answered HTTP 500"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"data": None},
        [],
        {"data": {"authorized_redirect_uri": 5}},
        {"data": {"authorized_redirect_uri": "ws://feeds.upstox.com/x"}},  # not encrypted
        {"data": {"authorized_redirect_uri": "wss://upstox.com.example.org/x"}},
        {"data": {"authorized_redirect_uri": "wss://evilupstox.com/x"}},
    ],
)
async def test_only_an_encrypted_address_on_upstoxs_own_site_is_opened(body: Any):
    socket = Socket()
    _, error = await drain(build(socket, api(200, body)[0]))
    assert "address" in str(error) and socket.addresses == []


async def test_silence_in_market_hours_ends_the_connection():
    provider = build(Socket(frame("market_info")), quiet_seconds=lambda: 0.02)
    events, error = await drain(provider)
    assert len(events) == 1 and "quiet" in str(error)


async def test_no_secret_reaches_an_error_a_log_or_the_health_view(caplog):
    caplog.set_level(logging.DEBUG)

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"no route, header {TOKEN}", request=request)

    texts = []
    first = build(Socket(), httpx.MockTransport(broken))
    second = build(Socket(end=OSError(f"cannot read {ADDRESS}")))
    await second.set_subscriptions(SUBS)
    for provider in (first, second):
        _, error = await drain(provider)
        assert error.__cause__ is None and error.__suppress_context__
        texts += [str(error), repr(provider), repr(provider.status())]
    texts += [caplog.text, json.dumps(UPSTOX_STANDARD.to_public())]
    for text in texts:
        assert TOKEN not in text and CODE not in text


async def test_against_a_real_local_websocket_server():
    """The same provider over a real socket: subscribe, receive, server goes away."""
    got: list[Any] = []

    async def serve(connection: Any) -> None:
        got.append(await connection.recv())
        await connection.send(frame("market_info"))
        await connection.send(frame("live_full"))
        await connection.close()

    async with websockets.serve(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        provider = build(lambda _: websockets.connect(f"ws://127.0.0.1:{port}"))
        await provider.set_subscriptions(SUBS)
        events, error = await drain(provider)
    assert isinstance(got[0], bytes) and json.loads(got[0])["method"] == "sub"
    assert len(events) == 4  # market state, option price, option book, index price
    assert "ConnectionClosed" in str(error)


async def test_the_contract_file_is_read_packed_or_plain_and_faults_are_named():
    rows = [{"instrument_type": "FUT"}, "noise"]
    asked: list[httpx.Request] = []

    def answer(content: bytes, status: int = 200) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            asked.append(request)
            return httpx.Response(status, content=content)

        return httpx.MockTransport(handle)

    packed = gzip.compress(json.dumps(rows).encode())
    assert await fetch_contract_rows(transport=answer(packed)) == [{"instrument_type": "FUT"}]
    assert await fetch_contract_rows(transport=answer(b"[]")) == []
    assert str(asked[0].url).endswith("/exchange/NSE.json.gz")
    assert "authorization" not in asked[0].headers
    for content, status in ((b"", 404), (b"{}", 200), (b"not json", 200), (packed[:20], 200)):
        with pytest.raises(FeedError, match="contract file"):
            await fetch_contract_rows(transport=answer(content, status))


def test_depth_modes_match_what_upstox_documents():
    assert UPSTOX_STANDARD.depth_modes == (DepthMode("full", 5, 2000),)
    assert (UPSTOX_PLUS.depth_levels, UPSTOX_PLUS.depth_modes[0].max_instruments) == (30, 50)
    assert not UPSTOX_STANDARD.may_be_shown_to_others and not UPSTOX_PLUS.may_be_shown_to_others
