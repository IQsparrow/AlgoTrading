"""Flattrade WebSocket feed (docs/20 section 2.3, D77, D80).

`parse_frame` and `on_frame` are pure enough to test without a socket. `run` reconnects with a
deterministic exponential backoff (D65: no jitter) and re-sends the subscriptions after each
connect. Every received frame, including the heartbeat reply, refreshes `last_message_at`.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.live.quotes import QUOTE_KINDS, Quote, QuoteBook

HEARTBEAT_SECONDS = 30
FLUSH_SECONDS = 1.0  # queued subscribe and unsubscribe frames go out at this cadence
MAX_BACKOFF_SECONDS = 60
NO_TOKEN_POLL_SECONDS = 5


@dataclass(frozen=True)
class Frame:
    kind: str
    exchange: str = ""
    token: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""


def parse_frame(text: str) -> Frame:
    try:
        raw = json.loads(text)
    except ValueError:
        return Frame(kind="invalid")
    if not isinstance(raw, dict):
        return Frame(kind="invalid")
    error = ""
    if raw.get("s") == "Not_Ok" or raw.get("stat") == "Not_Ok":
        error = str(raw.get("emsg", "rejected"))[:160]
    return Frame(
        kind=str(raw.get("t", "other")),
        exchange=str(raw.get("e", "")),
        token=str(raw.get("tk", "")),
        data=raw,
        error=error,
    )


def backoff_seconds(attempt: int) -> int:
    """1, 2, 4, ... seconds, capped at 60. Deterministic on purpose (D65)."""
    return int(min(MAX_BACKOFF_SECONDS, 2 ** max(0, attempt)))


def subscription_key(exchange: str, token: str) -> str:
    return f"{exchange}|{token}"


class FeedTransport(Protocol):
    async def connect(self, url: str) -> None: ...

    async def send(self, text: str) -> None: ...

    async def recv(self) -> str: ...

    async def close(self) -> None: ...


class FlattradeFeed:
    def __init__(
        self,
        *,
        url: str,
        credentials: Callable[[], tuple[str, str] | None],
        transport_factory: Callable[[], FeedTransport],
        quotes: QuoteBook,
        clock: Callable[[], datetime],
        stale_seconds: int,
        on_token_expired: Callable[[], None] = lambda: None,
        on_applied: Callable[[Quote], None] | None = None,
        heartbeat_seconds: int = HEARTBEAT_SECONDS,
    ) -> None:
        self._url = url
        self._credentials = credentials
        self._factory = transport_factory
        self.quotes = quotes
        self._clock = clock
        self._stale_seconds = stale_seconds
        self._on_token_expired = on_token_expired
        self._on_applied = on_applied
        self._heartbeat_seconds = heartbeat_seconds
        self.state = "IDLE"
        self._attempt = 0
        self.last_message_at: datetime | None = None
        self.last_error = ""
        self.subscriptions: set[str] = set()
        self.depth: set[str] = set()
        self.sent: list[str] = []  # frames sent on the current transport; used by tests
        self._lock = threading.Lock()  # the runner changes subscriptions from a worker thread
        self._outbox: list[tuple[str, str]] = []  # (frame kind, key) queued while connected

    def subscribe(self, keys: Iterable[tuple[str, str]], *, depth: bool = False) -> None:
        kind = "d" if depth else "t"
        with self._lock:
            target = self.depth if depth else self.subscriptions
            for exchange, token in keys:
                key = subscription_key(exchange, token)
                if key not in target:
                    target.add(key)
                    self._queue(kind, key)

    def unsubscribe(self, keys: Iterable[tuple[str, str]]) -> None:
        """Stop a contract on the wire too: the next flush sends the unsubscribe frame."""
        with self._lock:
            for exchange, token in keys:
                key = subscription_key(exchange, token)
                if key in self.subscriptions:
                    self.subscriptions.discard(key)
                    self._queue("u", key)
                if key in self.depth:
                    self.depth.discard(key)
                    self._queue("ud", key)

    def unsubscribe_depth(self, keys: Iterable[tuple[str, str]]) -> None:
        """Stop the order book of a contract and keep its quotes streaming (C-4)."""
        with self._lock:
            for exchange, token in keys:
                key = subscription_key(exchange, token)
                if key in self.depth:
                    self.depth.discard(key)
                    self._queue("ud", key)

    def subscription_count(self) -> int:
        return len(self.subscriptions) + len(self.depth)

    def _queue(self, kind: str, key: str) -> None:
        # Not connected: nothing is queued, because the next connect sends the full set.
        if self.state == "CONNECTED":
            self._outbox.append((kind, key))

    def connect_frame(self, uid: str, token: str) -> str:
        return json.dumps(
            {"t": "a", "uid": uid, "actid": uid, "source": "API", "accesstoken": token}
        )

    def subscribe_frames(self) -> list[str]:
        """The full set for a new connection. A snapshot supersedes any queued change."""
        with self._lock:
            self._outbox.clear()
            frames: list[str] = []
            if self.subscriptions:
                frames.append(json.dumps({"t": "t", "k": "#".join(sorted(self.subscriptions))}))
            if self.depth:
                frames.append(json.dumps({"t": "d", "k": "#".join(sorted(self.depth))}))
        return frames

    def drain_frames(self) -> list[str]:
        """Queued changes as frames, in order. Consecutive changes of one kind share a frame."""
        with self._lock:
            queued, self._outbox = self._outbox, []
        grouped: list[tuple[str, list[str]]] = []
        for kind, key in queued:
            if grouped and grouped[-1][0] == kind:
                grouped[-1][1].append(key)
            else:
                grouped.append((kind, [key]))
        return [json.dumps({"t": kind, "k": "#".join(keys)}) for kind, keys in grouped]

    def is_stale(self, now: datetime) -> bool:
        """No message of any kind for longer than the limit, or not connected (D77)."""
        if self.state != "CONNECTED" or self.last_message_at is None:
            return True
        return (now - self.last_message_at).total_seconds() > self._stale_seconds

    def on_frame(self, text: str, now: datetime) -> Frame:
        frame = parse_frame(text)
        if frame.kind == "invalid":
            return frame
        self.last_message_at = now
        if frame.error:
            self.last_error = frame.error
            if "session expired" in frame.error.lower() or "invalid session" in frame.error.lower():
                self.state = "TOKEN_EXPIRED"
                self._on_token_expired()
            return frame
        self.quotes.apply(frame, now)
        if self._on_applied is not None and frame.kind in QUOTE_KINDS and frame.exchange:
            quote = self.quotes.get(frame.exchange, frame.token)
            if quote is not None:
                self._on_applied(quote)
        return frame

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            creds = self._credentials()
            if creds is None:
                self.state = "NO_TOKEN"
                await self._sleep_unless_stopped(stop, NO_TOKEN_POLL_SECONDS)
                continue
            transport = self._factory()
            try:
                await self._session_loop(transport, creds, stop)
            except Exception as exc:  # any transport failure means reconnect
                self.last_error = type(exc).__name__
            finally:
                await _close_quietly(transport)
            if stop.is_set():
                break
            if self.state == "TOKEN_EXPIRED":
                await self._sleep_unless_stopped(stop, NO_TOKEN_POLL_SECONDS)
                continue
            self.state = "BACKOFF"
            await self._sleep_unless_stopped(stop, backoff_seconds(self._attempt))
            self._attempt += 1
        if self.state != "TOKEN_EXPIRED":
            self.state = "STOPPED"

    async def _session_loop(
        self, transport: FeedTransport, creds: tuple[str, str], stop: asyncio.Event
    ) -> None:
        self.state = "CONNECTING"
        await transport.connect(self._url)
        self.sent = []
        await self._send(transport, self.connect_frame(*creds))
        self.state = "CONNECTED"
        self._attempt = 0
        for frame in self.subscribe_frames():
            await self._send(transport, frame)
        heartbeat = asyncio.create_task(self._heartbeat(transport, stop))
        flush = asyncio.create_task(self._flush_loop(transport, stop))
        try:
            while not stop.is_set() and self.state == "CONNECTED":
                self.on_frame(await transport.recv(), self._clock())
        finally:
            heartbeat.cancel()
            flush.cancel()

    async def _send(self, transport: FeedTransport, text: str) -> None:
        self.sent.append(text)
        await transport.send(text)

    async def _heartbeat(self, transport: FeedTransport, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await asyncio.sleep(self._heartbeat_seconds)
            await self._send(transport, json.dumps({"t": "h"}))

    async def _flush_loop(self, transport: FeedTransport, stop: asyncio.Event) -> None:
        while not stop.is_set():
            for frame in self.drain_frames():
                await self._send(transport, frame)
            await asyncio.sleep(FLUSH_SECONDS)

    async def _sleep_unless_stopped(self, stop: asyncio.Event, seconds: float) -> None:
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
        except TimeoutError:
            return


async def _close_quietly(transport: FeedTransport) -> None:
    try:
        await transport.close()
    except Exception:  # the socket may already be gone
        return


class WebsocketsTransport:
    """The real socket, via the `websockets` package. Not exercised in CI (no network there)."""

    def __init__(self) -> None:
        self._ws: Any = None

    async def connect(self, url: str) -> None:
        import websockets

        self._ws = await websockets.connect(url, ping_interval=None)

    async def send(self, text: str) -> None:
        await self._ws.send(text)

    async def recv(self) -> str:
        message = await self._ws.recv()
        return message if isinstance(message, str) else message.decode("utf-8")

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
