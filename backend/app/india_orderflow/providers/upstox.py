"""Upstox Market Data Feed V3 (docs/indian-orderflow/02). Market data only.

The token is read only and never leaves this file: it goes to Upstox's own API host in one
header, and nothing here logs it, the one-time feed address, or a socket frame. There is no call
that could place an order, and no address outside Upstox is ever contacted.
"""

from __future__ import annotations

import asyncio
import gzip
import io
import json
import re
import ssl
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

import certifi
import httpx

from app.india_orderflow.events import (
    BookLevel,
    BookPicture,
    Contract,
    Event,
    FeedStatus,
    Tick,
)
from app.india_orderflow.providers.base import (
    BookMode,
    Capabilities,
    DepthMode,
    FeedError,
    Proof,
    ProviderStatus,
    RateLimited,
    Subscription,
    TokenEnded,
    Trades,
)
from app.india_orderflow.providers.upstox_wire import Feed, Response, decode
from app.orderflow.types import InvalidData

REST_BASE = "https://api.upstox.com/v3"
AUTHORIZE_PATH = "/feed/market-data-feed/authorize"
CONTRACT_FILE = "https://assets.upstox.com/market-quote/instruments/exchange/{exchange}.json.gz"
FEED_HOST_SUFFIX = ".upstox.com"
KEYS_PER_REQUEST = 100
MAX_PROBLEMS = 20
MAX_CONTRACT_FILE_BYTES = 512 * 1024 * 1024
ERROR_CODE = re.compile(r"^[A-Z0-9_]{3,24}$")

_DOCUMENTED = dict.fromkeys(
    (
        "depth_modes",
        "sequence",
        "trades",
        "last_trade",
        "order_count",
        "open_interest",
        "history_candles",
        "history_depth",
        "history_trades",
        "connections",
        "may_be_shown_to_others",
    ),
    Proof.DOCUMENTED,
)  # the book mode is not in Upstox's pages: it stays NOT_YET_TESTED until real messages show it

UPSTOX_STANDARD = Capabilities(
    provider="UPSTOX_STANDARD",
    label="Upstox (free standard feed)",
    depth_modes=(DepthMode("full", 5, 2000),),
    book_mode=BookMode.PICTURE,
    sequence=False,
    trades=Trades.NONE,
    last_trade=True,
    order_count=False,
    open_interest=True,
    history_candles=True,
    history_depth=False,
    history_trades=False,
    connections=2,
    may_be_shown_to_others=False,
    cost_note="Free with an Upstox account.",
    proof=_DOCUMENTED,
)
UPSTOX_PLUS = Capabilities(
    provider="UPSTOX_PLUS",
    label="Upstox Plus (30 levels for 50 contracts)",
    depth_modes=(DepthMode("full_d30", 30, 50), DepthMode("full", 5, 1500)),
    book_mode=BookMode.PICTURE,
    sequence=False,
    trades=Trades.NONE,
    last_trade=True,
    order_count=False,
    open_interest=True,
    history_candles=True,
    history_depth=False,
    history_trades=False,
    connections=5,
    may_be_shown_to_others=False,
    cost_note="Paid Upstox Plus plan. Its price is not in Upstox's developer pages.",
    max_instruments=1500,
    proof=_DOCUMENTED,
)

Connector = Callable[[str], AbstractAsyncContextManager[Any]]


def _connect(url: str) -> AbstractAsyncContextManager[Any]:
    import websockets

    context = ssl.create_default_context(cafile=certifi.where())
    return websockets.connect(url, ssl=context, max_size=2**22, open_timeout=15, close_timeout=1)


class UpstoxProvider:
    def __init__(
        self,
        token: str,
        *,
        now_ms: Callable[[], int],
        capabilities: Capabilities = UPSTOX_STANDARD,
        connector: Connector = _connect,
        transport: httpx.AsyncBaseTransport | None = None,
        quiet_seconds: Callable[[], float | None] = lambda: None,
    ) -> None:
        self.capabilities = capabilities
        self._token = token
        self._now_ms = now_ms
        self._connector = connector
        self._transport = transport
        self._quiet = quiet_seconds  # how long silence is normal now; None outside market hours
        self._wanted: dict[str, Subscription] = {}
        self._socket: Any = None
        self._status = ProviderStatus()

    def status(self) -> ProviderStatus:
        return self._status

    async def close(self) -> None:
        socket, self._socket = self._socket, None
        if socket is not None:
            await socket.close()

    # ------------------------------------------------------------------ connection

    async def _address(self) -> str:
        """A fresh feed address. It holds a one-time code, so it is never logged or shown."""
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(
                base_url=REST_BASE, timeout=15, transport=self._transport
            ) as http:
                response = await http.get(AUTHORIZE_PATH, headers=headers)
        except httpx.HTTPError as exc:  # no chaining: the request it carries holds the token
            raise FeedError(f"Upstox could not be reached ({type(exc).__name__})") from None
        if response.status_code in (401, 403):
            raise TokenEnded(
                "Upstox refused the token: it has ended or is not valid. Make a new one on "
                "Upstox's Developer Apps page and save it in Settings > Connections."
            )
        if response.status_code == 429:
            wait = _seconds(response.headers.get("retry-after"), 60.0)
            raise RateLimited(f"Upstox asked us to wait {wait:.0f} s", wait)
        if response.status_code != 200:
            raise FeedError(f"Upstox answered HTTP {response.status_code}{_error_code(response)}")
        try:
            address = response.json()["data"]["authorized_redirect_uri"]
            parts = urlsplit(address)
        except (ValueError, KeyError, TypeError, AttributeError):
            raise FeedError("Upstox's answer held no feed address") from None
        host = parts.hostname or ""
        if parts.scheme != "wss" or not host.endswith(FEED_HOST_SUFFIX):
            raise FeedError("Upstox gave a feed address that is not on its own site")
        return str(address)

    async def events(self) -> AsyncIterator[Event]:
        address = await self._address()
        try:
            async with self._connector(address) as socket:
                self._socket, self._status.connected = socket, True
                for frame in _requests("sub", list(self._wanted.values())):
                    await socket.send(frame)
                while True:
                    raw = await asyncio.wait_for(socket.recv(), self._quiet())
                    self._status.messages += 1
                    self._status.bytes_received += len(raw)
                    if not isinstance(raw, bytes):
                        self._problem("a text message arrived on a binary feed")
                        continue
                    try:
                        response = decode(raw)
                    except InvalidData as exc:
                        self._problem(str(exc))
                        continue
                    for event in self._events_of(response):
                        yield event
        except FeedError:
            raise
        except TimeoutError:
            raise FeedError("the feed went quiet in market hours") from None
        except Exception as exc:  # the type only: a socket error can quote the feed address
            raise FeedError(f"the feed failed ({type(exc).__name__})") from None
        finally:
            self._socket, self._status.connected = None, False

    async def set_subscriptions(self, wanted: Sequence[Subscription]) -> None:
        old, new = self._wanted, {sub.key: sub for sub in wanted}
        self._wanted = new
        socket = self._socket
        if socket is None:
            return  # the next connection subscribes to the whole list
        gone = [sub for key, sub in old.items() if key not in new]
        added = [sub for key, sub in new.items() if key not in old]
        moved = [
            sub for key, sub in new.items() if key in old and old[key].mode.name != sub.mode.name
        ]
        frames = [
            *_requests("unsub", gone),
            *_requests("sub", added),
            *_requests("change_mode", moved),
        ]
        try:
            for frame in frames:
                await socket.send(frame)
        except Exception:  # the connection is going: the next one subscribes to the whole list
            await self.close()

    # ------------------------------------------------------------------ messages to events

    def _problem(self, text: str) -> None:
        self._status.invalid += 1
        self._status.problems.append(text)
        del self._status.problems[:-MAX_PROBLEMS]

    def _events_of(self, response: Response) -> list[Event]:
        received = self._now_ms()
        sent = response.current_ts or None
        if response.type == "market_info":
            return [FeedStatus(self.capabilities.provider, received, dict(response.market), sent)]
        found: list[Event] = []
        for key, feed in response.feeds.items():
            sub = self._wanted.get(key)
            if sub is None:
                self._status.unknown_keys += 1
                continue
            if feed.kind == "market":
                self._status.modes_seen.add(feed.mode)
            try:
                found.extend(
                    _normalise(self.capabilities.provider, sub.contract, feed, received, sent)
                )
            except InvalidData as exc:  # one bad contract must not cost the others their update
                self._problem(f"{sub.contract.id}: {exc}")
        return found


def _seconds(text: str | None, default: float) -> float:
    try:
        return max(0.0, float(text)) if text else default
    except ValueError:
        return default


def _error_code(response: httpx.Response) -> str:
    """Upstox's own error code, when the answer names one. Never the answer's free text."""
    try:
        code = response.json()["errors"][0]["errorCode"]
    except (ValueError, KeyError, IndexError, TypeError):
        return ""
    return f" ({code})" if isinstance(code, str) and ERROR_CODE.match(code) else ""


def _requests(method: str, subs: list[Subscription]) -> Iterator[bytes]:
    """Subscription requests, sent as binary frames as Upstox asks. One per mode and per
    `KEYS_PER_REQUEST` contracts."""
    by_mode: dict[str, list[str]] = {}
    for sub in subs:
        by_mode.setdefault(sub.mode.name, []).append(sub.key)
    for mode, keys in by_mode.items():
        for start in range(0, len(keys), KEYS_PER_REQUEST):
            data: dict[str, Any] = {"instrumentKeys": keys[start : start + KEYS_PER_REQUEST]}
            if method != "unsub":
                data["mode"] = mode
            body = {"guid": uuid.uuid4().hex, "method": method, "data": data}
            yield json.dumps(body, separators=(",", ":")).encode()


def _whole(value: float, what: str) -> int | None:
    """A quantity that arrives as a floating-point number. Zero means it was not sent."""
    if value == 0:
        return None
    if value < 0 or value != int(value):
        raise InvalidData(f"{what} {value} is not a whole, positive number")
    return int(value)


def _normalise(
    provider: str, contract: Contract, feed: Feed, received_ms: int, sent_ms: int | None
) -> list[Event]:
    """One contract's part of a message as our events. A zero is "not sent" in this format."""
    found: list[Event] = []
    ltpc = feed.ltpc
    if ltpc is not None or feed.kind in ("market", "first_level"):
        if feed.vtt < 0 or (ltpc is not None and ltpc.ltq < 0):
            raise InvalidData("a negative volume or quantity")
        found.append(
            Tick(
                provider,
                contract.id,
                received_ms,
                exchange_ms=(ltpc.ltt or None) if ltpc else None,
                last_price=contract.ticks(ltpc.ltp) if ltpc and ltpc.ltp else None,
                last_qty=(ltpc.ltq or None) if ltpc else None,
                day_volume=feed.vtt or None,
                open_interest=_whole(feed.oi, "open interest"),
                average_price=Decimal(repr(feed.atp)) if feed.atp > 0 else None,
                total_buy_qty=_whole(feed.tbq, "total buy quantity"),
                total_sell_qty=_whole(feed.tsq, "total sell quantity"),
            )
        )
    if feed.has_depth:
        bids, asks = [], []
        for quote in feed.quotes:  # a row without a price is an empty slot, not a level
            if quote.bid_p:
                bids.append(BookLevel(contract.ticks(quote.bid_p), quote.bid_q))
            if quote.ask_p:
                asks.append(BookLevel(contract.ticks(quote.ask_p), quote.ask_q))
        found.append(
            BookPicture(
                provider,
                contract.id,
                received_ms,
                tuple(bids),
                tuple(asks),
                levels_sent=len(feed.quotes),
                exchange_ms=sent_ms,  # the server's send time: the book has no time of its own
            )
        )
    return found


def _unpack(content: bytes) -> list[dict[str, Any]]:
    if content[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(content)) as packed:
            content = packed.read(MAX_CONTRACT_FILE_BYTES + 1)
    if len(content) > MAX_CONTRACT_FILE_BYTES:
        raise InvalidData("the contract file is larger than expected")
    rows = json.loads(content)
    if not isinstance(rows, list):
        raise InvalidData("the contract file is not a list")
    return [row for row in rows if isinstance(row, dict)]


async def fetch_contract_rows(
    exchange: str = "NSE", *, transport: httpx.AsyncBaseTransport | None = None
) -> list[dict[str, Any]]:
    """Upstox's public daily contract file for one exchange (no token is sent)."""
    try:
        async with httpx.AsyncClient(timeout=60, transport=transport) as http:
            response = await http.get(CONTRACT_FILE.format(exchange=exchange))
    except httpx.HTTPError as exc:
        raise FeedError(f"the contract file could not be fetched ({type(exc).__name__})") from None
    if response.status_code != 200:
        raise FeedError(f"the contract file answered HTTP {response.status_code}")
    try:
        return await asyncio.to_thread(_unpack, response.content)
    except (OSError, EOFError, ValueError) as exc:
        raise FeedError(f"the contract file could not be read ({type(exc).__name__})") from None
