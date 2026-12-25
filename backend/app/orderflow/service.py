"""The one collector this backend process runs. It starts when the owner asks for it, and again
after a restart if the owner left it running."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.orderflow import history, rules
from app.orderflow.adapters.base import MarketDataAdapter
from app.orderflow.adapters.binance import BinanceFuturesAdapter
from app.orderflow.adapters.mock import MockAdapter
from app.orderflow.alerts import WallAlerts
from app.orderflow.backtest import Runner
from app.orderflow.book import BookStatus
from app.orderflow.collector import Collector, instrument_view, now_ms
from app.orderflow.recorder import Limits, Recorder, Sessions
from app.orderflow.registry import InstrumentRegistry
from app.orderflow.runs import PaperRuns
from app.orderflow.strategy_alert import StrategyAlert
from app.orderflow.types import InstrumentSpec
from app.orderflow.walls import WallEvent

log = logging.getLogger(__name__)

ADAPTERS: dict[str, Callable[[], MarketDataAdapter]] = {
    "binance": lambda: BinanceFuturesAdapter(now_ms=now_ms),
    "mock": lambda: MockAdapter(now_ms=now_ms),
}
SOURCES = (
    {"id": "binance", "label": BinanceFuturesAdapter.label, "simulated": False},
    {"id": "mock", "label": MockAdapter.label, "simulated": True},
)


def _sessions() -> Session:
    from app.db.base import SessionLocal

    session: Session = SessionLocal()
    return session


class OrderFlowService:
    def __init__(self) -> None:
        self.source: str | None = None
        self.collector: Collector | None = None
        self.registry = InstrumentRegistry(ADAPTERS, now_ms)
        self.recording = False  # the owner's switch; a recording needs a running feed as well
        self.recorder: Recorder | None = None
        self.sessions: Sessions = _sessions
        self.alerts = WallAlerts()
        self.strategy = StrategyAlert()
        self.paper = PaperRuns(lambda: self.sessions())
        self.backtests = Runner(lambda: self.sessions())
        self._checks: set[asyncio.Task[None]] = set()
        self._checking = asyncio.Lock()  # one bar after the other, so alerts keep their order
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self, source: str, symbol: str | None = None) -> None:
        """Idempotent for the running source and symbol; another one replaces it. Never switches by
        itself: a failed real feed stays failed rather than turning into simulated data."""
        async with self._lock:
            if self.running and self.source == source and symbol in (None, self.symbol):
                return
            await self._stop("another feed was started")
            self.source = source
            self.collector = Collector(ADAPTERS[source](), symbol=symbol)
            self.collector.walls.on_event = self._wall_event
            self.collector.on_minute = self._minutes_over
            self.collector.on_book = self._book_changed
            if self.recording:
                self._record(self.collector)
            self._task = asyncio.create_task(self.collector.run())

    @property
    def symbol(self) -> str | None:
        """The symbol in use: the one asked for, or the adapter's choice once it is known."""
        if self.collector is None:
            return None
        spec = self.collector.instrument
        return self.collector.symbol or (None if spec is None else spec.symbol)

    def _wall_event(self, event: WallEvent) -> None:
        spec = self.active()
        if spec is not None:
            self.alerts.take(spec, event)

    def _book_changed(self, at_ms: int) -> None:
        if self.collector is not None:
            self.paper.quote(self.collector, at_ms)

    def _minutes_over(self, before_ms: int, now_ms: int) -> None:
        """Runs on the feed's loop, so the check itself goes elsewhere. After a break of the feed
        several minutes are over at once; only the last bar is checked."""
        if self.collector is not None:
            self.paper.minutes_over(self.collector, before_ms, now_ms)
        chosen = self.strategy.watched
        if chosen is None:
            return
        end = now_ms - now_ms % chosen.length_ms
        if end > before_ms:
            task = asyncio.create_task(self.check_strategy(end))
            self._checks.add(task)
            task.add_done_callback(self._checks.discard)

    async def check_strategy(self, end_ms: int) -> None:
        async with self._checking:
            await self._check_strategy(end_ms)

    async def _check_strategy(self, end_ms: int) -> None:
        """The watched strategy at the bar that ended, and the one before it."""
        chosen, source = self.strategy.watched, self.collector
        if chosen is None or source is None or source.instrument is None:
            return
        spec, first = source.instrument, end_ms - 2 * chosen.length_ms
        marks, events = rules.book_facts(source)
        try:
            with self.sessions() as db:
                since = rules.span(chosen.dsl, first, end_ms)
                minutes = await history.minutes_of(source, since, end_ms, db, spec)
            facts = rules.Facts(spec, minutes, marks, events)
            found = await asyncio.to_thread(rules.evaluate, chosen.dsl, facts, first, end_ms)
        except Exception:  # the feed must go on, and the log must tell
            log.exception("the watched strategy could not be checked")
            return
        self.strategy.take(spec, chosen, found, end_ms)

    def active(self) -> InstrumentSpec | None:
        return None if self.collector is None else self.collector.instrument

    async def instruments(self) -> list[dict[str, Any]]:
        """Every source with its gold perpetuals, or the reason its list could not be read."""
        active = self.active()
        out = []
        for source in SOURCES:
            listing = await self.registry.read(str(source["id"]))
            out.append(
                {
                    **source,
                    "error": listing.error,
                    "instruments": [
                        {**instrument_view(spec), "running": self.running and spec == active}
                        for spec in listing.instruments
                    ],
                }
            )
        return out

    async def record(self, on: bool) -> None:
        """Turn the recording on or off. On again after it failed begins a new one."""
        async with self._lock:
            self.recording = on
            running = self.recorder is not None and self.recorder.status == "recording"
            if on and not running and self.collector is not None:
                self._record(self.collector)
            elif not on and self.recorder is not None:
                await self.recorder.finish("the recording was switched off")

    def _record(self, collector: Collector) -> None:
        self.recorder = Recorder(collector, self.sessions, Limits.of(get_settings()))
        self.recorder.start()

    async def stop(self, reason: str = "the feed was stopped") -> None:
        async with self._lock:
            await self._stop(reason)

    async def _stop(self, reason: str) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self.recorder is not None:  # after the collector, so its last events are in
            await self.recorder.finish(reason)
        self._task = None
        self.recorder = None
        self.collector = None
        self.source = None

    def view(self, depth: int) -> dict[str, Any]:
        out: dict[str, Any] = {
            "running": self.running,
            "source": self.source,
            "sources": list(SOURCES),
        }
        if self.collector is None:
            out.update(
                status=BookStatus.STOPPED.value,
                usable=False,
                reason="",
                instrument=None,
                available=[],
                book=None,
                flow=None,
                quality=[],
                health=None,
            )
        else:
            out.update(self.collector.view(depth))
            out["health"]["recording"] = (
                self.recorder is not None and self.recorder.status == "recording"
            )
        return out


_service: OrderFlowService | None = None


def get_service() -> OrderFlowService:
    global _service
    if _service is None:
        _service = OrderFlowService()
    return _service
