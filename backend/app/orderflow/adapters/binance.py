"""Binance USD-M Futures public market data (no account, no key).

Endpoints as documented on developers.binance.com and checked against the live service on
2026-12-25 (docs/orderflow/REPOSITORY_ANALYSIS.md): depth is on the `/public` route, aggregate
trades on `/market`. The book excludes retail-price-improvement (RPI) orders; the trade quantity
`q` includes RPI fills and `nq` leaves them out.
"""

from __future__ import annotations

import asyncio
import json
import ssl
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Any

import certifi
import httpx

from app.orderflow.adapters.base import AdapterHealth, FeedError, RateLimited
from app.orderflow.types import (
    DepthSnapshot,
    DepthUpdate,
    InstrumentSpec,
    InvalidData,
    Level,
    TradePrint,
)

REST_BASE = "https://fapi.binance.com"
WS_BASE = "wss://fstream.binance.com"
CLOCK_SAMPLES = 4
SNAPSHOT_LIMIT = 1000  # request weight 20 of 2400 a minute
GOLD_ASSETS = ("XAU", "XAUT", "PAXG")  # spot-gold perpetual first, then the tokenised ones
PERPETUAL_TYPES = ("PERPETUAL", "TRADIFI_PERPETUAL")
QUIET_DEPTH_SECONDS = 30  # the gold book changes many times a second; silence means a dead socket

Connector = Callable[[str], AbstractAsyncContextManager[Any]]


def _connect(url: str) -> AbstractAsyncContextManager[Any]:
    import websockets

    context = ssl.create_default_context(cafile=certifi.where())
    # The venue is slow to answer a close; waiting longer only delays Stop and a server shutdown.
    return websockets.connect(url, ssl=context, max_size=2**22, open_timeout=15, close_timeout=1)


class BinanceFuturesAdapter:
    venue = "binance_usdm"
    label = "Binance USD-M Futures (public data)"
    simulated = False
    trade_history = True

    def __init__(
        self,
        *,
        connector: Connector = _connect,
        transport: httpx.AsyncBaseTransport | None = None,
        now_ms: Callable[[], int],
    ) -> None:
        self._connector = connector
        self._transport = transport
        self._now_ms = now_ms
        self._http: httpx.AsyncClient | None = None
        self._health = AdapterHealth()

    async def connect(self) -> None:
        self._http = httpx.AsyncClient(base_url=REST_BASE, timeout=15, transport=self._transport)
        # The venue's clock against ours, from the quickest of a few answers: the first one also
        # pays for the TLS handshake, which would shift the offset.
        samples: list[tuple[int, int]] = []
        for _ in range(CLOCK_SAMPLES):
            before = self._now_ms()
            body = await self._get("/fapi/v1/time")
            after = self._now_ms()
            samples.append((after - before, int(body["serverTime"]) - (before + after) // 2))
        self._health = AdapterHealth(connected=True, clock_offset_ms=min(samples)[1])

    async def disconnect(self) -> None:
        self._health.connected = False
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def get_health_status(self) -> AdapterHealth:
        return self._health

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if self._http is None:
            raise FeedError("not connected")
        try:
            response = await self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise FeedError(f"Binance could not be reached ({type(exc).__name__})") from exc
        if response.status_code in (418, 429):  # rate limited, or banned for ignoring it
            wait = float(response.headers.get("retry-after", "60"))
            raise RateLimited(f"Binance asked us to wait {wait:.0f} s", wait)
        if response.status_code != 200:
            raise FeedError(f"Binance answered HTTP {response.status_code}")
        self._health.bytes_received += len(response.content)
        return response.json()

    async def get_instruments(self) -> list[InstrumentSpec]:
        body = await self._get("/fapi/v1/exchangeInfo")
        found: list[InstrumentSpec] = []
        for row in body.get("symbols", []):
            if (
                row.get("baseAsset") not in GOLD_ASSETS
                or row.get("quoteAsset") != "USDT"
                or row.get("contractType") not in PERPETUAL_TYPES
                or row.get("status") != "TRADING"
            ):
                continue
            filters = {f["filterType"]: f for f in row["filters"]}
            tick = Decimal(filters["PRICE_FILTER"]["tickSize"]).normalize()
            step = Decimal(filters["LOT_SIZE"]["stepSize"]).normalize()
            found.append(
                InstrumentSpec(
                    venue=self.venue,
                    symbol=row["symbol"],
                    instrument_type="PERPETUAL",
                    base_asset=row["baseAsset"],
                    quote_asset=row["quoteAsset"],
                    tick_size=tick,
                    step_size=step,
                    price_precision=max(0, -int(tick.as_tuple().exponent)),
                    qty_precision=max(0, -int(step.as_tuple().exponent)),
                    contract_multiplier=Decimal(1),  # USD-M quantity is in the base asset
                    data_source=self.venue,
                )
            )
        return sorted(found, key=lambda i: GOLD_ASSETS.index(i.base_asset))

    async def fetch_snapshot(self, instrument: InstrumentSpec) -> DepthSnapshot:
        body = await self._get(
            "/fapi/v1/depth", {"symbol": instrument.symbol, "limit": SNAPSHOT_LIMIT}
        )
        try:
            return DepthSnapshot(
                last_update_id=int(body["lastUpdateId"]),
                bids=_levels(instrument, body["bids"]),
                asks=_levels(instrument, body["asks"]),
                exchange_ts_ms=int(body["E"]),
                received_ts_ms=self._now_ms(),
                bids_complete=len(body["bids"]) < SNAPSHOT_LIMIT,
                asks_complete=len(body["asks"]) < SNAPSHOT_LIMIT,
            )
        except (KeyError, TypeError) as exc:
            raise InvalidData(f"depth snapshot is missing {exc}") from exc

    async def fetch_trades(
        self, instrument: InstrumentSpec, from_id: int, limit: int
    ) -> list[TradePrint]:
        """Request weight 20 of 2400 a minute, at most 1,000 trades."""
        body = await self._get(
            "/fapi/v1/aggTrades",
            {"symbol": instrument.symbol, "fromId": from_id, "limit": min(limit, 1000)},
        )
        if not isinstance(body, list):
            raise InvalidData("the trade history is not a list")
        now = self._now_ms()
        return [_trade(instrument, row, now) for row in body]

    async def _stream(self, url: str, quiet_seconds: float | None) -> AsyncIterator[Any]:
        try:
            async with self._connector(url) as socket:
                while True:
                    raw = await asyncio.wait_for(socket.recv(), quiet_seconds)
                    self._health.messages += 1
                    self._health.bytes_received += len(raw)
                    yield json.loads(raw)
        except FeedError:
            raise
        except TimeoutError as exc:
            raise FeedError("the stream went quiet") from exc
        except Exception as exc:  # any socket or decoding failure means: reconnect and rebuild
            raise FeedError(f"the stream failed ({type(exc).__name__})") from exc

    async def subscribe_depth(self, instrument: InstrumentSpec) -> AsyncIterator[DepthUpdate]:
        url = f"{WS_BASE}/public/ws/{instrument.symbol.lower()}@depth@100ms"
        async for msg in self._stream(url, QUIET_DEPTH_SECONDS):
            yield parse_depth(instrument, msg, self._now_ms())

    async def subscribe_trades(self, instrument: InstrumentSpec) -> AsyncIterator[TradePrint]:
        url = f"{WS_BASE}/market/ws/{instrument.symbol.lower()}@aggTrade"
        async for msg in self._stream(url, None):  # trades can pause; the socket pings cover it
            yield parse_trade(instrument, msg, self._now_ms())

    def subscribe_candles(self, instrument: InstrumentSpec, timeframe: str) -> AsyncIterator[Any]:
        raise NotImplementedError("candles are not part of the proof of concept (OF-104)")


def _levels(instrument: InstrumentSpec, rows: Any) -> tuple[Level, ...]:
    return tuple((instrument.ticks(price), instrument.steps(qty)) for price, qty in rows)


def parse_depth(instrument: InstrumentSpec, msg: Any, received_ms: int) -> DepthUpdate:
    try:
        if msg["e"] != "depthUpdate" or msg["s"] != instrument.symbol:
            raise InvalidData("not a depth update for this instrument")
        return DepthUpdate(
            first_id=int(msg["U"]),
            final_id=int(msg["u"]),
            prev_final_id=int(msg["pu"]),
            bids=_levels(instrument, msg["b"]),
            asks=_levels(instrument, msg["a"]),
            exchange_ts_ms=int(msg["E"]),
            received_ts_ms=received_ms,
        )
    except (KeyError, TypeError) as exc:
        raise InvalidData(f"depth update is missing {exc}") from exc


def parse_trade(instrument: InstrumentSpec, msg: Any, received_ms: int) -> TradePrint:
    try:
        if msg["e"] != "aggTrade" or msg["s"] != instrument.symbol:
            raise InvalidData("not an aggregate trade for this instrument")
    except (KeyError, TypeError) as exc:
        raise InvalidData(f"trade is missing {exc}") from exc
    return _trade(instrument, msg, received_ms)


def _trade(instrument: InstrumentSpec, msg: Any, received_ms: int) -> TradePrint:
    """The same fields in the stream and in the history."""
    try:
        return TradePrint(
            trade_id=int(msg["a"]),
            price=instrument.ticks(msg["p"]),
            qty=instrument.steps(msg["q"]),
            normal_qty=None if msg.get("nq") is None else instrument.steps(msg["nq"]),
            aggressor="SELL" if msg["m"] else "BUY",  # m: the buyer was the resting order
            exchange_ts_ms=int(msg["T"]),
            received_ts_ms=received_ms,
            source_event="aggTrade",
            first_fill_id=int(msg["f"]),
            last_fill_id=int(msg["l"]),
        )
    except (KeyError, TypeError) as exc:
        raise InvalidData(f"trade is missing {exc}") from exc
