"""Replays of recorded data: the live engines, fed from files, on a clock of their own.

A replay belongs to the person who opened it. It never touches the live feed, and nothing it
shows comes from after its own clock.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from app.core.errors import NotFoundError, ValidationError
from app.orderflow.adapters.base import AdapterHealth
from app.orderflow.collector import (
    BACKFILL_MOST,
    CATCH_UP_TRIES,
    Collector,
    instrument_view,
    iso,
)
from app.orderflow.flow import MINUTE
from app.orderflow.recorded import Event, Part, events
from app.orderflow.types import DepthSnapshot, InstrumentSpec, TradePrint

log = logging.getLogger(__name__)

SPEEDS = (1, 2, 5, 10, 30, 60)
Speed = Literal[1, 2, 5, 10, 30, 60]
FRAME_SECONDS = 0.05
WORK_SECONDS = 0.015  # at most this long at once: the live feed runs on the same loop
QUIET_MS = 30_000  # a longer space without any event is jumped over
AHEAD_MS = 5 * MINUTE  # a jump forward up to this far runs on; any other one is built anew
IDLE_SECONDS = 15 * 60.0
MOST_REPLAYS = 3
CATCH_UP_MS = CATCH_UP_TRIES * 100


class _Files:
    """Stands where the live collector has its venue. It is never connected to anything."""

    def __init__(self, spec: InstrumentSpec) -> None:
        self.venue, self.label, self.simulated = spec.venue, "Recording", spec.simulated
        self.trade_history = False

    def get_health_status(self) -> AdapterHealth:
        return AdapterHealth()


class ReplayEngine(Collector):
    """The state at one moment of the recorded time. `advance` moves it forward."""

    def __init__(self, spec: InstrumentSpec, found: list[Part], at_ms: int) -> None:
        self.now = 0  # recorded arrival time; it only grows
        super().__init__(_Files(spec), clock=lambda: self.now)  # type: ignore[arg-type]
        self.instrument = spec
        self.available = [spec.symbol]
        self._events = events(found, at_ms)
        self._next: Event | None = next(self._events, None)
        self._early: tuple[int, DepthSnapshot] | None = None  # ahead of the stream; and since when

    @property
    def next_ms(self) -> int | None:
        return None if self._next is None else self._next[0]

    def advance(self, to_ms: int, stop: Callable[[], bool] = lambda: False) -> bool:
        """Take in what arrived up to `to_ms`. False when `stop` ended it before."""
        while self._next is not None and self._next[0] <= to_ms:
            if stop():
                return False
            at, kind, content = self._next
            self.now = max(self.now, at)
            self._take(kind, content)
            self._next = next(self._events, None)
        self.now = max(self.now, to_ms)
        return True

    def _take(self, kind: str, content: Any) -> None:
        if kind == "depth":
            self._connected, self.last_error = True, ""
            self.take_depth(content)
            if self._early is not None:
                self._renew(*self._early)
        elif kind == "trade":
            self.take_trade(content)
        elif kind == "backfilled":
            self._fetched(content)
        elif kind == "renew":
            self.builder.begin_refresh()
        elif kind == "snapshot":
            if self.builder.synced:
                self._renew(self.now, content)
            else:
                self.builder.on_snapshot(content)
                self._after_book_change()
        elif kind == "part":
            if self.instrument is not None and self.instrument.simulated:
                self.flow.renumbered()
            if content is not None:
                last_id, last_ms = content
                self.flow.resume(last_id, last_ms, BACKFILL_MOST)
        else:  # an outage, or the end of a recording
            self._early = None
            self._connected = False
            self.last_error = (content if kind == "outage" else f"Not recorded: {content}") or (
                "Not recorded"
            )
            self.builder.reset("not connected")
            self.flow.interrupted()

    def _fetched(self, trade: TradePrint) -> None:
        """A lost trade that the recording got back from the venue's history."""
        number = trade.trade_id
        hole = next((h for h in self.flow.holes if h.first_id <= number <= h.last_id), None)
        self.count_trade(trade, backfilled=True)
        if hole is not None and not hole.left:
            count = hole.last_id - hole.first_id + 1
            self.quality.found(
                hole.first_id - 1,
                hole.last_id + 1,
                f"{count} trades never arrived; fetched from the venue's history",
            )

    def _renew(self, since: int, snapshot: DepthSnapshot) -> None:
        """As the live collector: a snapshot ahead of the stream waits for it, up to 3 s."""
        result = self.builder.refresh(snapshot)
        if result.status == "early" and self.now - since <= CATCH_UP_MS:
            self._early = (since, snapshot)
            return
        self._early = None
        self.builder.cancel_refresh()
        self.renewed(result, since)


@dataclass(frozen=True)
class Window:
    spec: InstrumentSpec
    parts: list[Part]  # from some hours before `start_ms`, for what a chart shows at the start
    start_ms: int
    end_ms: int


class Replay:
    def __init__(self, user: str, window: Window) -> None:
        self.id = uuid.uuid4().hex
        self.user = user
        self.window = window
        self.engine: ReplayEngine | None = None  # None until the first moment is built
        self.playing = False
        self.speed: Speed = 1
        self.loading = False
        self.error = ""
        self.skipped: tuple[int, int] | None = None
        self.used = time.monotonic()
        self._position = float(window.start_ms)  # finer than the engine's whole milliseconds
        self._turn = 0  # the newest jump wins
        self._task = asyncio.create_task(self._run())

    def close(self) -> None:
        self._turn += 1  # ends a jump that is being built
        self.playing = False
        self._task.cancel()

    @property
    def ended(self) -> bool:
        return self.engine is not None and self.engine.now >= self.window.end_ms

    def current(self) -> ReplayEngine | None:
        self.used = time.monotonic()
        return self.engine

    async def seek(self, at_ms: int) -> None:
        """Returns when that moment is on screen, or when a newer jump took over."""
        at_ms = min(max(at_ms, self.window.start_ms), self.window.end_ms)
        self._turn += 1
        turn = self._turn
        self.loading, self.skipped = True, None
        try:
            engine = self.engine
            if engine is not None and 0 <= at_ms - engine.now <= AHEAD_MS and not self.error:
                while not engine.advance(at_ms, _within(WORK_SECONDS)):
                    await asyncio.sleep(0)
                    if turn != self._turn:
                        return
            else:
                engine = await asyncio.to_thread(self._build, at_ms, turn)
        except Exception as exc:
            if turn == self._turn:
                self._failed(exc)
            return
        finally:
            if turn == self._turn:
                self.loading = False
        if turn == self._turn:
            self.engine, self.error, self._position = engine, "", float(engine.now)

    def _build(self, at_ms: int, turn: int) -> ReplayEngine:
        engine = ReplayEngine(self.window.spec, self.window.parts, at_ms)
        engine.advance(at_ms, lambda: turn != self._turn)
        return engine

    def _failed(self, exc: Exception) -> None:
        self.playing = False
        if isinstance(exc, FileNotFoundError):
            self.error = "A recorded file was deleted. Open the day again."
        else:
            log.error("order flow replay failed", exc_info=exc)
            self.error = "The recording could not be read; see the server log."

    async def _run(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(FRAME_SECONDS)
            now = time.monotonic()
            passed, last = now - last, now
            if not self.playing or self.loading or self.engine is None:
                continue
            try:
                self._step(self.engine, passed)
            except Exception as exc:
                self._failed(exc)

    def _step(self, engine: ReplayEngine, passed: float) -> None:
        end = self.window.end_ms
        target = min(self._position + passed * 1000 * self.speed, end)
        coming = engine.next_ms
        quiet_to = end if coming is None else min(coming, end)
        if quiet_to - target > QUIET_MS:
            self.skipped = (int(target), quiet_to)
            target = quiet_to if coming is None or coming > end else quiet_to - 1000
        if engine.advance(int(target), _within(WORK_SECONDS)):
            self._position = target
        else:
            self._position = float(engine.now)  # the computer cannot keep up: time runs slower
        if engine.now >= end:
            self.playing = False

    def view(self) -> dict[str, Any]:
        engine, window = self.current(), self.window
        return {
            "id": self.id,
            "instrument": instrument_view(window.spec),
            "mode": "REPLAY",
            "from": iso(window.start_ms),
            "to": iso(window.end_ms),
            "at": None if engine is None else iso(engine.now),
            "status": "CONNECTING" if engine is None else engine.status().value,
            "reason": "" if engine is None else engine.last_error or engine.builder.last_problem,
            "playing": self.playing,
            "speed": self.speed,
            "loading": self.loading,
            "ended": self.ended,
            "error": self.error,
            "skipped": None if self.skipped is None else [iso(at) for at in self.skipped],
        }


def _within(seconds: float) -> Callable[[], bool]:
    until = time.monotonic() + seconds
    return lambda: time.monotonic() > until


class Replays:
    """The open replays of this server: one for each person, and only a few in all."""

    def __init__(self) -> None:
        self._open: dict[str, Replay] = {}  # by user

    def _tidy(self) -> None:
        for user, replay in list(self._open.items()):
            if time.monotonic() - replay.used > IDLE_SECONDS:
                self._open.pop(user).close()

    def open(self, user: str, window: Window) -> Replay:
        self._tidy()
        if user in self._open:
            self._open.pop(user).close()
        elif len(self._open) >= MOST_REPLAYS:
            raise ValidationError(f"{MOST_REPLAYS} replays are open already; close one first")
        replay = self._open[user] = Replay(user, window)
        return replay

    def get(self, user: str, replay_id: str) -> Replay:
        self._tidy()
        replay = self._open.get(user)
        if replay is None or replay.id != replay_id:
            raise NotFoundError("this replay is closed; open the day again")
        return replay

    def find(self, user: str, replay_id: str) -> ReplayEngine | None:
        with contextlib.suppress(NotFoundError):
            return self.get(user, replay_id).current()
        return None

    def close(self, user: str, replay_id: str) -> None:
        self.get(user, replay_id)
        self._open.pop(user).close()

    def close_all(self) -> None:
        for replay in self._open.values():
            replay.close()
        self._open.clear()


replays = Replays()
