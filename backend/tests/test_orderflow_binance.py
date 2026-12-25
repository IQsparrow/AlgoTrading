"""Binance adapter against recorded message shapes. No network."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.orderflow.adapters.base import FeedError, RateLimited
from app.orderflow.adapters.binance import BinanceFuturesAdapter, parse_depth, parse_trade
from app.orderflow.types import InstrumentSpec, InvalidData

# Shapes captured from the live public streams on 2026-12-25.
DEPTH = {
    "e": "depthUpdate", "E": 1798206678436, "T": 1798206678365, "s": "XAUUSDT", "ps": "XAUUSDT",
    "U": 12544859867006, "u": 12544859869731, "pu": 12544859857752,
    "b": [["3614.10", "0.332"], ["3643.25", "39.300"]], "a": [["3643.30", "0.000"]], "st": 1,
}  # fmt: skip
TRADE = {
    "e": "aggTrade", "E": 1798206680926, "a": 128796768, "s": "XAUUSDT", "p": "3643.25",
    "q": "0.005", "nq": "0.004", "f": 300129763, "l": 300129765, "T": 1798206680776, "m": True,
    "st": 1,
}  # fmt: skip


def _symbol(symbol: str, base: str, kind: str, status: str = "TRADING", quote: str = "USDT"):
    return {
        "symbol": symbol, "baseAsset": base, "quoteAsset": quote, "contractType": kind,
        "status": status,
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.0100"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001"},
        ],
    }  # fmt: skip


EXCHANGE_INFO = {
    "symbols": [
        _symbol("PAXGUSDT", "PAXG", "PERPETUAL"),
        _symbol("XAUUSDC", "XAU", "TRADIFI_PERPETUAL", quote="USDC"),
        _symbol("BTCUSDT", "BTC", "PERPETUAL"),
        _symbol("XAUUSDT", "XAU", "TRADIFI_PERPETUAL"),
        _symbol("XAUTUSDT", "XAUT", "PERPETUAL", status="SETTLING"),
    ]
}


def _handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/fapi/v1/time":
        return httpx.Response(200, json={"serverTime": 1_500})
    if path == "/fapi/v1/exchangeInfo":
        return httpx.Response(200, json=EXCHANGE_INFO)
    if path == "/fapi/v1/depth":
        assert request.url.params["symbol"] == "XAUUSDT" and request.url.params["limit"] == "1000"
        return httpx.Response(
            200,
            json={
                "lastUpdateId": 9,
                "E": 5,
                "T": 4,
                "bids": [["1.00", "2"]],
                "asks": [["1.01", "3"]],
            },
        )
    return httpx.Response(404)


class _Socket:
    def __init__(self, messages: list[str]) -> None:
        self._messages = messages

    async def recv(self) -> str:
        if not self._messages:
            raise ConnectionError("closed")
        return self._messages.pop(0)


def _adapter(messages: list[str] | None = None, handler=_handler):
    urls: list[str] = []

    @asynccontextmanager
    async def connector(url: str):
        urls.append(url)
        yield _Socket(list(messages or []))

    adapter = BinanceFuturesAdapter(
        connector=connector, transport=httpx.MockTransport(handler), now_ms=lambda: 1_000
    )
    return adapter, urls


async def _gold(adapter: BinanceFuturesAdapter) -> InstrumentSpec:
    await adapter.connect()
    return (await adapter.get_instruments())[0]


async def test_finds_the_live_gold_perpetual_first():
    adapter, _ = _adapter()
    await adapter.connect()
    found = await adapter.get_instruments()
    assert [i.symbol for i in found] == ["XAUUSDT", "PAXGUSDT"]
    gold = found[0]
    assert gold.instrument_id == "binance_usdm:XAUUSDT"
    assert (str(gold.tick_size), gold.price_precision) == ("0.01", 2)
    assert adapter.get_health_status().clock_offset_ms == 500


async def test_reads_the_snapshot_and_both_streams_on_their_documented_routes():
    adapter, urls = _adapter([json.dumps(DEPTH)])
    gold = await _gold(adapter)
    snapshot = await adapter.fetch_snapshot(gold)
    assert snapshot.last_update_id == 9
    assert (snapshot.bids, snapshot.asks) == (((100, 2000),), ((101, 3000),))
    with pytest.raises(FeedError):
        async for update in adapter.subscribe_depth(gold):
            assert update.prev_final_id == DEPTH["pu"]
            assert update.bids == ((361410, 332), (364325, 39300))
            assert update.asks == ((364330, 0),)
    with pytest.raises(InvalidData):  # the fake sends a depth message on the trade stream
        async for _ in adapter.subscribe_trades(gold):
            pass
    assert urls == [
        "wss://fstream.binance.com/public/ws/xauusdt@depth@100ms",
        "wss://fstream.binance.com/market/ws/xauusdt@aggTrade",
    ]


async def test_a_trade_the_buyer_rested_for_is_a_sell():
    adapter, _ = _adapter()
    gold = await _gold(adapter)
    trade = parse_trade(gold, TRADE, 7)
    assert (trade.aggressor, trade.qty, trade.normal_qty, trade.price) == ("SELL", 5, 4, 364325)
    assert (trade.first_fill_id, trade.last_fill_id) == (300129763, 300129765)
    assert parse_trade(gold, {**TRADE, "m": False}, 7).aggressor == "BUY"


@pytest.mark.parametrize(
    "change", [{"pu": None}, {"s": "BTCUSDT"}, {"b": [["3643.251", "1"]]}, {"a": [["1.00", "-1"]]}]
)
async def test_a_message_that_does_not_fit_is_refused(change):
    adapter, _ = _adapter()
    gold = await _gold(adapter)
    message = {k: v for k, v in {**DEPTH, **change}.items() if v is not None}
    with pytest.raises(InvalidData):
        parse_depth(gold, message, 0)


async def test_a_rate_limit_says_how_long_to_wait():
    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "17"})

    adapter, _ = _adapter(handler=limited)
    with pytest.raises(RateLimited) as caught:
        await adapter.connect()
    assert caught.value.retry_after == 17


def test_no_adapter_can_place_an_order():
    names = " ".join(n for n in dir(BinanceFuturesAdapter) if not n.startswith("__")).lower()
    assert not any(word in names for word in ("order", "cancel", "leverage", "account", "key"))


async def test_the_clock_offset_comes_from_the_quickest_answer() -> None:
    # The first call takes 900 ms (handshake), the later ones 100 ms; the venue is 1,000 ms ahead.
    clock = [0]
    taken = iter([900, 100, 100, 100])

    def handler(request: httpx.Request) -> httpx.Response:
        wait = next(taken)
        clock[0] += wait
        return httpx.Response(200, json={"serverTime": clock[0] - 50 + 1_000})

    adapter = BinanceFuturesAdapter(now_ms=lambda: clock[0], transport=httpx.MockTransport(handler))
    await adapter.connect()
    await adapter.disconnect()
    assert adapter.get_health_status().clock_offset_ms == 1_000
