"""The live OrderFlow connection of a browser (docs/orderflow/API_DESIGN.md, section 3), and the
rules every such connection keeps: `serve` is used by the Indian order flow too.

The first message carries the access token; it never goes in the address, where logs would keep it.
Read only: nothing a browser sends here changes the feed.
"""

from __future__ import annotations

import contextlib
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal, Protocol
from urllib.parse import urlsplit

import anyio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.core.errors import AuthError
from app.core.security import decode_token
from app.db import base as database
from app.db.models import User
from app.orderflow.collector import Collector
from app.orderflow.flow import INTERVALS
from app.orderflow.replay import replays
from app.orderflow.service import get_service
from app.orderflow.stream import (
    MAX_MINUTES,
    DomRequest,
    DomStream,
    FootprintRequest,
    FootprintStream,
    HeatmapRequest,
    HeatmapStream,
    Stream,
)

router = APIRouter(prefix="/orderflow", tags=["orderflow feed"])

AUTH_SECONDS = 5.0
FRAME_SECONDS = 0.1
QUIET_SECONDS = 3.0  # a message at least this often, so a browser can tell a dead line
SEND_SECONDS = 30.0  # a browser that takes longer than this for one message is let go
CLOSE_SECONDS = 1.0  # a browser that does not read does not read the goodbye either
RECHECK_SECONDS = 60.0  # the sign-in must still hold
MAX_SOCKETS = 4  # for each user
MAX_REQUEST = 4_096

BAD_REQUEST, NOT_SIGNED_IN, NOT_ALLOWED, TOO_SLOW, TOO_MANY = 4400, 4401, 4403, 4408, 4429

_open: Counter[str] = Counter()


class Sender(Protocol):
    def next(self) -> dict[str, Any] | None:
        """The message to send now, or None when nothing changed."""


@dataclass(frozen=True)
class Screens:
    """What one address offers: the messages it reads, and what a subscription is sent."""

    messages: TypeAdapter[Any]
    stream: Callable[[Any, str], Sender]  # the message and the user's id
    role: str | None = None  # only for users with this role


class AuthMessage(BaseModel):
    type: Literal["auth"]
    token: str = Field(min_length=1, max_length=MAX_REQUEST)


RowSize = Literal[1, 2, 5, 10, 20, 50, 100]


class HeatmapParams(BaseModel):
    row: RowSize = 5
    minutes: int = Field(default=15, ge=1, le=MAX_MINUTES)


class FootprintParams(BaseModel):
    interval: Literal["1m", "3m", "5m", "15m", "30m", "1h"] = "1m"
    row: RowSize = 10
    bars: int = Field(default=30, ge=1, le=120)
    ratio: int = Field(default=3, ge=2, le=10)
    min_qty: Decimal = Field(default=Decimal(0), ge=0, le=1_000_000)


class DomParams(BaseModel):
    row: RowSize = 1
    half: int = Field(default=15, ge=5, le=50)
    minutes: Literal[1, 5, 15, 60, 240] = 15


class _Subscribe(BaseModel):
    type: Literal["subscribe"]
    instrument_id: str = Field(min_length=1, max_length=80)
    replay_id: str | None = Field(default=None, max_length=40)  # none: the live feed


class HeatmapSubscribe(_Subscribe):
    channel: Literal["heatmap"]
    params: HeatmapParams = Field(default_factory=HeatmapParams)


class FootprintSubscribe(_Subscribe):
    channel: Literal["footprint"]
    params: FootprintParams = Field(default_factory=FootprintParams)


class DomSubscribe(_Subscribe):
    channel: Literal["dom"]
    params: DomParams = Field(default_factory=DomParams)


SubscribeMessage = HeatmapSubscribe | FootprintSubscribe | DomSubscribe


def _stream(message: SubscribeMessage, user: str) -> Stream:
    """Live and replay never share a subscription: which one is settled here, for good."""
    replay_id = message.replay_id

    def running() -> Collector | None:
        return get_service().collector

    def replayed() -> Collector | None:
        return None if replay_id is None else replays.find(user, replay_id)

    stream = _channel(message, running if replay_id is None else replayed)
    stream.mode = "LIVE" if replay_id is None else "REPLAY"
    return stream


def _channel(message: SubscribeMessage, running: Callable[[], Collector | None]) -> Stream:
    params = message.params
    if isinstance(params, HeatmapParams):
        return HeatmapStream(
            HeatmapRequest(message.instrument_id, params.row, params.minutes), running
        )
    if isinstance(params, DomParams):
        return DomStream(
            DomRequest(message.instrument_id, params.row, params.half, params.minutes), running
        )
    request = FootprintRequest(
        message.instrument_id,
        INTERVALS[params.interval],
        params.row,
        params.bars,
        params.ratio,
        params.min_qty,
    )
    return FootprintStream(request, running)


Message = TypeAdapter[AuthMessage | SubscribeMessage](
    Annotated[
        AuthMessage | Annotated[SubscribeMessage, Field(discriminator="channel")],
        Field(discriminator="type"),
    ]
)


class Refused(Exception):
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code, self.reason = code, reason


def _signed_in(token: str, role: str | None) -> str:
    with database.SessionLocal() as db:
        user = db.get(User, decode_token(token))
        if user is None or not user.is_active:
            raise AuthError("user not found")
        if role is not None and user.role != role:
            raise Refused(NOT_ALLOWED, f"for a server {role} only")
        return str(user.id)


async def _check(token: str, role: str | None) -> str:
    try:
        return await run_in_threadpool(_signed_in, token, role)
    except AuthError as exc:
        raise Refused(NOT_SIGNED_IN, "sign in again") from exc


def _same_site(socket: WebSocket) -> bool:
    """A page of another site may not open this. Programs send no Origin."""
    origin = socket.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == socket.headers.get("host")


async def _receive(socket: WebSocket, messages: TypeAdapter[Any]) -> Any:
    message = await socket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    text = message.get("text")
    if text is None or len(text) > MAX_REQUEST:
        raise Refused(BAD_REQUEST, "send a short text message")
    try:
        return messages.validate_json(text)
    except ValidationError as exc:
        raise Refused(BAD_REQUEST, "the message was not understood") from exc


class _Connection:
    def __init__(self, socket: WebSocket, screens: Screens) -> None:
        self.socket = socket
        self.screens = screens
        self.token = ""
        self.user = ""
        self.stream: Sender | None = None

    async def sign_in(self) -> None:
        try:
            with anyio.fail_after(AUTH_SECONDS):
                first = await _receive(self.socket, self.screens.messages)
        except TimeoutError as exc:
            raise Refused(NOT_SIGNED_IN, "no sign-in message came") from exc
        if not isinstance(first, AuthMessage):
            raise Refused(NOT_SIGNED_IN, "the first message must sign in")
        self.user = await _check(first.token, self.screens.role)
        self.token = first.token

    async def listen(self) -> None:
        while True:
            message = await _receive(self.socket, self.screens.messages)
            if isinstance(message, AuthMessage):  # a renewed token on the same connection
                if await _check(message.token, self.screens.role) != self.user:
                    raise Refused(NOT_SIGNED_IN, "another user signed in")
                self.token = message.token
                continue
            self.stream = self.screens.stream(message, self.user)

    async def send(self) -> None:
        quiet_since = checked = time.monotonic()
        while True:
            now = time.monotonic()
            if now - checked > RECHECK_SECONDS:
                await _check(self.token, self.screens.role)
                checked = now
            message: dict[str, Any] | None = None if self.stream is None else self.stream.next()
            if message is None and now - quiet_since > QUIET_SECONDS:
                message = {"channel": "alive"}
            if message is None:
                await anyio.sleep(FRAME_SECONDS)
                continue
            try:
                with anyio.fail_after(SEND_SECONDS):
                    await self.socket.send_json(message)
            except TimeoutError as exc:
                raise Refused(TOO_SLOW, "the browser read too slowly") from exc
            quiet_since = now
            # The parts of a snapshot follow each other; the pause still lets the book go first.
            snapshot = message.get("type") == "snapshot"
            await anyio.sleep(0 if snapshot else FRAME_SECONDS)


@router.websocket("/ws")
async def orderflow_socket(socket: WebSocket) -> None:
    await serve(socket, Screens(Message, _stream))


async def serve(socket: WebSocket, screens: Screens) -> None:
    """One browser, from its sign-in to its goodbye."""
    if not _same_site(socket):
        await socket.close(1008)  # before accepting: the browser sees a refused connection
        return
    await socket.accept()
    connection = _Connection(socket, screens)
    try:
        await connection.sign_in()
        with _seat(connection.user):
            async with anyio.create_task_group() as both:  # the first to fail ends the other
                both.start_soon(connection.listen)
                both.start_soon(connection.send)
    except* Refused as refused:
        exc = _first(refused)
        with contextlib.suppress(RuntimeError, WebSocketDisconnect, TimeoutError):
            with anyio.fail_after(CLOSE_SECONDS):
                await socket.close(exc.code, exc.reason)
    except* WebSocketDisconnect:
        pass


@contextlib.contextmanager
def _seat(user: str) -> Iterator[None]:
    if _open[user] >= MAX_SOCKETS:
        raise Refused(TOO_MANY, f"at most {MAX_SOCKETS} live screens at a time")
    _open[user] += 1
    try:
        yield
    finally:
        _open[user] -= 1
        if _open[user] <= 0:
            del _open[user]


def _first(group: BaseExceptionGroup[Refused]) -> Refused:
    found = group.exceptions[0]
    return _first(found) if isinstance(found, BaseExceptionGroup) else found
