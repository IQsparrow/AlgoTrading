"""Runs one adapter: reconnects, rebuilds the book, adds up trades and reports its own health.

One event loop owns all of it, so readers on the same loop see a consistent state without locks.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from app.orderflow.adapters.base import FeedError, MarketDataAdapter, RateLimited
from app.orderflow.book import BookBuilder, BookStatus, RefreshResult
from app.orderflow.flow import HOUR, MINUTE, Hole, Reset, Row, TradeFlow
from app.orderflow.footprint import Footprint
from app.orderflow.heatmap import Column, Heatmap, take
from app.orderflow.marks import Marks
from app.orderflow.quality import QualityEvent, QualityLog
from app.orderflow.types import (
    DepthSnapshot,
    DepthUpdate,
    InstrumentSpec,
    InvalidData,
    TradePrint,
)
from app.orderflow.walls import GRACE_MS, Walls

log = logging.getLogger(__name__)

STALE_AFTER_MS = 5_000
SNAPSHOT_MIN_SECONDS = 2.0  # never ask for snapshots faster than this
BACKOFF_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
LATENCY_SAMPLES = 600
CHECK_SECONDS = 600.0  # compare the book with the venue's, and renew it, this often
CATCH_UP_TRIES = 30  # tenths of a second to wait for the stream to reach a snapshot
SHOWN_EVENTS = 20
BACKFILL_WAIT_SECONDS = 2.0  # before asking for lost trades, and between two tries
BACKFILL_PAGE = 1_000
BACKFILL_PAUSE_SECONDS = 1.0  # between pages: half of what the venue allows
BACKFILL_TRIES = 3
BACKFILL_MOST = 50_000  # trades; a longer hole stays one


class EventSink(Protocol):
    """Gets every event as it arrived, before any engine reads it. It must return at once."""

    def depth(self, update: DepthUpdate) -> None: ...
    def snapshot(self, snapshot: DepthSnapshot) -> None: ...
    def trade(self, trade: TradePrint, backfilled: bool) -> None: ...
    async def last_trade(self, instrument: InstrumentSpec) -> tuple[int, int] | None:
        """Number and time of the last trade an earlier recording holds."""
        ...


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Collector:
    def __init__(
        self,
        adapter: MarketDataAdapter,
        *,
        clock: Callable[[], int] = now_ms,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        stale_after_ms: int = STALE_AFTER_MS,
        symbol: str | None = None,
        check_seconds: float = CHECK_SECONDS,
    ) -> None:
        self.adapter = adapter
        self.symbol = symbol  # None: the adapter's first choice
        self.quality = QualityLog()
        self.builder = BookBuilder(on_problem=self._book_problem)
        self.checks = 0  # times our book was compared with the venue's
        self.mismatches = 0
        self.last_check_ms: int | None = None
        self._check_seconds = check_seconds
        self.flow = TradeFlow()
        self.footprint = Footprint(self.flow)
        self.heat = Heatmap()
        self.walls = Walls()
        self.marks = Marks()
        self.walls.on_second = self._second_read
        self.on_minute: Callable[[int, int], None] | None = None  # minutes over: before and now
        self._minute_ms = 0
        self.on_book: Callable[[int], None] | None = None  # the proven book changed; venue's time
        self.instrument: InstrumentSpec | None = None
        self.available: list[str] = []
        self.started_ms = clock()
        self.reconnects = 0
        self.invalid_messages = 0
        self.last_error = ""
        self._clock = clock
        self._sleep = sleep
        self._stale_after_ms = stale_after_ms
        self._connected = False
        self._ever_connected = False
        self._latency: deque[int] = deque(maxlen=LATENCY_SAMPLES)
        self._last_event_ms: int | None = None
        self._need_snapshot = asyncio.Event()
        self._need_refresh = asyncio.Event()
        self._need_trades = asyncio.Event()
        self.sink: EventSink | None = None
        self.backfilled = 0

    def _book_problem(self, kind: str, detail: str, from_id: int | None, to_id: int | None) -> None:
        self.quality.begin(kind, detail, self._clock(), from_id, to_id)

    async def run(self) -> None:
        """Until cancelled. Any failure drops the book, waits, and builds it again."""
        attempt = 0
        while True:
            applied_before = self.builder.applied
            asked_wait = 0.0
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except RateLimited as exc:
                self.last_error, asked_wait = str(exc), exc.retry_after
                self._session_failed("rate_limited")
            except InvalidData as exc:
                self.last_error = str(exc)
                self.invalid_messages += 1
                self._session_failed("invalid")
            except FeedError as exc:
                self.last_error = str(exc)
                self._session_failed("disconnect")
            except Exception:  # a bug must show up in the log and on screen, not end the task
                log.exception("order flow collector failed")
                self.last_error = "the collector failed; see the server log"
                self._session_failed("failed")
            finally:
                self._connected = False
                self.builder.reset("disconnected")
                self.flow.interrupted()
                await self.adapter.disconnect()
            self.reconnects += 1
            if self.builder.applied > applied_before:  # it worked for a while: start over
                attempt = 0
            backoff = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
            attempt += 1
            await self._sleep(max(backoff, asked_wait))

    def _session_failed(self, kind: str) -> None:
        """The hole begins at the last good change, not when the silence was noticed."""
        last_good = self.builder.last_applied_ms if self.builder.synced else None
        self.quality.begin(kind, self.last_error, last_good or self._clock())

    async def _session(self) -> None:
        await self.adapter.connect()
        found = await self.adapter.get_instruments()
        if not found:
            raise FeedError("no gold perpetual is trading on this venue")
        chosen = found[0]
        if self.symbol is not None:  # never swap the owner's choice for another contract
            named = [i for i in found if i.symbol == self.symbol]
            if not named:
                raise FeedError(f"{self.symbol} is not trading on this venue")
            chosen = named[0]
        self.instrument = chosen
        self.available = [i.symbol for i in found]
        if self.sink is not None and self.adapter.trade_history and self.flow.last_id is None:
            last = await self.sink.last_trade(chosen)
            if last is not None:
                self.flow.resume(*last, BACKFILL_MOST)
        self._connected = self._ever_connected = True
        self.last_error = ""
        self._need_snapshot.clear()
        self._need_refresh.clear()
        tasks = [
            asyncio.create_task(self._depth(chosen)),
            asyncio.create_task(self._trades(chosen)),
            asyncio.create_task(self._snapshots(chosen)),
            asyncio.create_task(self._refreshes(chosen)),
            asyncio.create_task(self._backfills(chosen)),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # raises what stopped it
            raise FeedError("the stream ended")
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _depth(self, instrument: InstrumentSpec) -> None:
        # A bad depth message raises out of here: the book can no longer be trusted.
        async for update in self.adapter.subscribe_depth(instrument):
            if self.sink is not None:
                self.sink.depth(update)
            self.take_depth(update)

    def take_depth(self, update: DepthUpdate) -> None:
        """One change of the book through every engine. A replay calls it too."""
        before = self.builder.last_applied_ms
        if before is not None and update.received_ts_ms - before > self._stale_after_ms:
            self.quality.note(
                "stale", "no change of the book arrived", before, update.received_ts_ms
            )
        passed = self.heat.ends_a_second(update.exchange_ts_ms)
        rested = take(self.builder) if passed else None
        self.builder.on_update(update)
        # Only an unbroken chain proves that the book did not change unseen before this event.
        self.heat.advance(update.exchange_ts_ms, rested if self.builder.synced else None)
        self.walls.follow(self.heat, self.flow)
        self._minutes_over()
        self._seen(update.exchange_ts_ms, update.received_ts_ms)
        self._after_book_change()
        if self.on_book is not None and self.builder.synced:
            self.on_book(update.exchange_ts_ms)

    def _second_read(self, column: Column) -> None:
        self.marks.take(column, self.walls.confirmed)

    def _minutes_over(self) -> None:
        """Told once the walls have read all of the minute, so its figures are final."""
        settled = self.heat.settled_ms - GRACE_MS
        minute = settled - settled % MINUTE
        if minute <= self._minute_ms:
            return
        before, self._minute_ms = self._minute_ms, minute
        if before and self.on_minute is not None:
            self.on_minute(before, minute)

    @property
    def read_ms(self) -> int:
        """The end of the last minute the walls have read in full; 0 before the first."""
        return self._minute_ms

    def _after_book_change(self) -> None:
        if self.builder.needs_snapshot:
            self._need_snapshot.set()
        elif self.builder.synced:
            self.quality.book_restored(self._clock())
            if self.builder.near_edge:
                self._need_refresh.set()

    async def _trades(self, instrument: InstrumentSpec) -> None:
        async for trade in self.adapter.subscribe_trades(instrument):
            if self.sink is not None:
                self.sink.trade(trade, False)
            self.take_trade(trade)

    def take_trade(self, trade: TradePrint) -> None:
        """One live trade through every engine. A replay calls it too."""
        lost = self.flow.missing
        self.count_trade(trade)
        if self.flow.missing > lost:
            hole = self.flow.holes[-1]
            self.quality.note(
                "trades_missing",
                f"{hole.left} trades never arrived",
                hole.start_ms,
                hole.end_ms,
                state="lost",
                from_id=hole.first_id - 1,
                to_id=hole.last_id + 1,
            )
            self._need_trades.set()
        self._last_event_ms = trade.received_ts_ms

    def count_trade(self, trade: TradePrint, backfilled: bool = False) -> None:
        if self.flow.add(trade, live=not backfilled):
            self.footprint.add(trade)
            self.walls.add(trade)
            self.backfilled += backfilled

    async def _backfills(self, instrument: InstrumentSpec) -> None:
        """Ask the venue's history for trades that never arrived. Depth cannot be asked for."""
        if self.adapter.trade_history and self.flow.holes:
            self._need_trades.set()  # from before a reconnect
        while True:
            await self._need_trades.wait()
            self._need_trades.clear()
            wait = BACKFILL_WAIT_SECONDS
            while self.adapter.trade_history and (open_holes := self._fillable()):
                await self._sleep(wait)  # the venue needs a moment to list its newest trades
                hole = open_holes[0]
                hole.tries += 1
                try:
                    await self._fill(instrument, hole)
                except RateLimited as exc:
                    wait = max(BACKFILL_WAIT_SECONDS, exc.retry_after)
                except (FeedError, InvalidData) as exc:
                    log.warning("lost trades could not be fetched: %s", exc)

    def _fillable(self) -> list[Hole]:
        return [
            hole
            for hole in self.flow.holes
            if hole.tries < BACKFILL_TRIES and hole.left <= BACKFILL_MOST
        ]

    async def _fill(self, instrument: InstrumentSpec, hole: Hole) -> None:
        count, number = hole.left, hole.first_id
        while hole.left and number <= hole.last_id:
            limit = min(BACKFILL_PAGE, hole.last_id - number + 1)
            page = await self.adapter.fetch_trades(instrument, number, limit)
            inside = [t for t in page if number <= t.trade_id <= hole.last_id]
            if not inside:
                return
            for trade in inside:
                if trade.trade_id not in hole.arrived_late:
                    if self.sink is not None:
                        self.sink.trade(trade, True)
                    self.count_trade(trade, backfilled=True)
            number = inside[-1].trade_id + 1
            await self._sleep(BACKFILL_PAUSE_SECONDS)
        if not hole.left:
            self.quality.found(
                hole.first_id - 1,
                hole.last_id + 1,
                f"{count} trades never arrived; fetched from the venue's history",
            )

    async def _snapshots(self, instrument: InstrumentSpec) -> None:
        while True:
            await self._need_snapshot.wait()
            self._need_snapshot.clear()
            while self.builder.needs_snapshot:
                self.builder.on_snapshot(await self._fetch_snapshot(instrument))
                self._after_book_change()
                await self._sleep(SNAPSHOT_MIN_SECONDS)

    async def _fetch_snapshot(self, instrument: InstrumentSpec) -> DepthSnapshot:
        snapshot = await self.adapter.fetch_snapshot(instrument)
        if self.sink is not None:
            self.sink.snapshot(snapshot)
        return snapshot

    async def _refreshes(self, instrument: InstrumentSpec) -> None:
        """Renew the book from a new snapshot, on time and when the price nears the edge of what the
        last one covered. Each renewal also proves, or corrects, the book we had."""
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._need_refresh.wait(), self._check_seconds)
            self._need_refresh.clear()
            wait = SNAPSHOT_MIN_SECONDS
            try:
                await self._refresh(instrument)
            except RateLimited as exc:  # the stream still runs, so the book stays
                self.quality.begin("check_failed", str(exc), self._clock())
                wait = max(wait, exc.retry_after)
            except FeedError as exc:
                self.quality.begin("check_failed", str(exc), self._clock())
            finally:
                self.builder.cancel_refresh()
            await self._sleep(wait)

    async def _refresh(self, instrument: InstrumentSpec) -> None:
        if not self.builder.begin_refresh():
            return
        started = self._clock()
        snapshot = await self._fetch_snapshot(instrument)
        result = self.builder.refresh(snapshot)
        for _ in range(CATCH_UP_TRIES):
            if result.status != "early":
                break
            await self._sleep(0.1)
            result = self.builder.refresh(snapshot)
        self.renewed(result, started)

    def renewed(self, result: RefreshResult, started: int) -> None:
        if result.status != "done":
            return  # the book was dropped meanwhile, or the venue answered with an old one
        now = self._clock()
        self.checks += 1
        self.last_check_ms = now
        self.quality.end("check_failed", now)
        if result.differences:
            self.mismatches += 1
            self.quality.note(
                "mismatch",
                f"{result.differences} levels differed from the venue's book and were corrected",
                started,
                now,
            )

    def _seen(self, exchange_ms: int, received_ms: int) -> None:
        offset = self.adapter.get_health_status().clock_offset_ms
        self._latency.append(received_ms + offset - exchange_ms)
        self._last_event_ms = received_ms

    def status(self) -> BookStatus:
        if not self._connected:
            return BookStatus.DISCONNECTED if self.last_error else BookStatus.CONNECTING
        return self.builder.status(self._clock(), self._stale_after_ms)

    def view(self, depth: int = 10) -> dict[str, Any]:
        """Everything the panel shows, as text. A book that is not VALID or STALE has no prices."""
        status = self.status()
        spec = self.instrument
        now = self._clock()
        latency = sorted(self._latency)
        health = self.adapter.get_health_status()
        out: dict[str, Any] = {
            "status": status.value,
            # Only a proven, current book with both sides may ever feed a signal.
            "usable": status is BookStatus.VALID
            and bool(self.builder.book.bids)
            and bool(self.builder.book.asks),
            "reason": self.last_error or self.builder.last_problem,
            "instrument": None if spec is None else instrument_view(spec),
            "available": self.available,
            "book": None,
            "flow": None,
            "quality": [_event(e, now) for e in self.quality.latest(SHOWN_EVENTS)],
            "health": {
                "started_at": iso(self.started_ms),
                "last_event_at": None if self._last_event_ms is None else iso(self._last_event_ms),
                "last_event_age_ms": None
                if self._last_event_ms is None
                else max(0, now - self._last_event_ms),
                "latency_ms_p50": latency[len(latency) // 2] if latency else None,
                "latency_ms_p95": latency[int(len(latency) * 0.95)] if latency else None,
                "messages": health.messages,
                "bytes_received": health.bytes_received,
                "updates_applied": self.builder.applied,
                "updates_ignored": self.builder.ignored,
                "sequence_gaps": self.builder.gaps,
                "crossed_books": self.builder.crossed_books,
                "snapshots": self.builder.snapshots,
                "reconnects": self.reconnects,
                "invalid_messages": self.invalid_messages,
                "book_checks": self.checks,
                "book_mismatches": self.mismatches,
                "last_check_at": None if self.last_check_ms is None else iso(self.last_check_ms),
                "quality_events": self.quality.total,
                "recording": False,  # the service knows (app/orderflow/service.py)
                "backfilled_trades": self.backfilled,
            },
        }
        if spec is None:
            return out
        if self.builder.synced:
            out["book"] = _book(spec, self.builder, depth)
        out["flow"] = _flow(spec, self.flow, self.venue_now())
        return out

    def venue_now(self) -> int:
        """The venue's clock: bars are cut by the time the venue put on a trade."""
        return self._clock() + self.adapter.get_health_status().clock_offset_ms

    def delta(
        self, interval_ms: int, limit: int, reset: Reset = "session", window_ms: int = HOUR
    ) -> list[dict[str, Any]]:
        if self.instrument is None:
            return []
        rows = self.flow.series(interval_ms, limit, self.venue_now(), reset, window_ms)
        return [_row(self.instrument, row) for row in rows]

    def trades(
        self, limit: int, *, min_steps: int = 0, before: int | None = None, large: bool = False
    ) -> list[dict[str, Any]]:
        """The newest trades first, from the last ones in memory."""
        if self.instrument is None:
            return []
        if large:
            found = [(x.trade, x.threshold) for x in self.flow.large]
        else:
            found = [(t, 0) for t in self.flow.trades]
        found = [
            (t, threshold)
            for t, threshold in found
            if t.qty >= min_steps and (before is None or t.trade_id < before)
        ]
        found.sort(key=lambda item: item[0].trade_id, reverse=True)
        return [_trade(self.instrument, t, threshold) for t, threshold in found[:limit]]


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat(timespec="milliseconds")


def _event(event: QualityEvent, now_ms: int) -> dict[str, Any]:
    ended = event.ended_ms
    return {
        "number": event.number,
        "kind": event.kind,
        "detail": event.detail,
        "state": event.state,
        "started_at": iso(event.started_ms),
        "ended_at": None if ended is None else iso(ended),
        "seconds": round(((now_ms if ended is None else ended) - event.started_ms) / 1000, 1),
        "from_id": event.from_id,
        "to_id": event.to_id,
        "repeats": event.repeats,
    }


def instrument_view(spec: InstrumentSpec) -> dict[str, Any]:
    return {
        "instrument_id": spec.instrument_id,
        "venue": spec.venue,
        "symbol": spec.symbol,
        "instrument_type": spec.instrument_type,
        "base_asset": spec.base_asset,
        "quote_asset": spec.quote_asset,
        "tick_size": str(spec.tick_size),
        "step_size": str(spec.step_size),
        "price_precision": spec.price_precision,
        "qty_precision": spec.qty_precision,
        "contract_multiplier": str(spec.contract_multiplier),
        "data_source": spec.data_source,
        "simulated": spec.simulated,
    }


def _book(spec: InstrumentSpec, builder: BookBuilder, depth: int) -> dict[str, Any]:
    book = builder.book
    bids, asks = book.top(depth)

    def side(levels: list[tuple[int, int]]) -> list[dict[str, str]]:
        total = 0
        rows = []
        for price, qty in levels:
            total += qty
            rows.append(
                {
                    "price": spec.price_text(price),
                    "qty": spec.qty_text(qty),
                    "cumulative": spec.qty_text(total),
                }
            )
        return rows

    bid, ask = book.best_bid, book.best_ask
    both = bid is not None and ask is not None
    return {
        "best_bid": None if bid is None else spec.price_text(bid),
        "best_ask": None if ask is None else spec.price_text(ask),
        "spread": spec.price_text(ask - bid) if both else None,  # type: ignore[operator]
        "mid": f"{(bid + ask) * spec.tick_size / 2:.{spec.price_precision + 1}f}"  # type: ignore[operator]
        if both
        else None,
        "bids": side(bids),
        "asks": side(asks),
        "levels_held": {"bids": len(book.bids), "asks": len(book.asks)},
        # Prices outside this range are unknown, not empty. None: that side is complete.
        "known_from": None if builder.known_low is None else spec.price_text(builder.known_low),
        "known_to": None if builder.known_high is None else spec.price_text(builder.known_high),
    }


def _percent(delta: int, volume: int) -> str | None:
    if not volume:
        return None
    return str((Decimal(delta) * 100 / Decimal(volume)).quantize(Decimal("0.1"), ROUND_HALF_UP))


def _signed(spec: InstrumentSpec, steps: int) -> str:
    return ("-" if steps < 0 else "") + spec.qty_text(abs(steps))


def _row(spec: InstrumentSpec, row: Row) -> dict[str, Any]:
    bar = row.bar

    def price(ticks: int | None) -> str | None:
        return None if ticks is None else spec.price_text(ticks)

    return {
        "time": iso(bar.start_ms),
        "open": price(bar.open),
        "high": price(bar.high),
        "low": price(bar.low),
        "close": price(bar.close),
        "buy": spec.qty_text(bar.buy),
        "sell": spec.qty_text(bar.sell),
        "volume": spec.qty_text(bar.volume),
        "delta": _signed(spec, bar.delta),
        "delta_percent": _percent(bar.delta, bar.volume),
        "trades": bar.trades,
        "complete": row.complete,
        "forming": row.forming,
        "cvd": _signed(spec, row.cvd),
        "cvd_complete": row.cvd_complete,
    }


def _trade(spec: InstrumentSpec, trade: TradePrint, threshold: int = 0) -> dict[str, Any]:
    out = {
        "trade_id": trade.trade_id,
        "time": iso(trade.exchange_ts_ms),
        "price": spec.price_text(trade.price),
        "qty": spec.qty_text(trade.qty),
        "side": trade.aggressor,
        "source_event": trade.source_event,
    }
    if threshold:
        value = trade.price * spec.tick_size * trade.qty * spec.step_size
        out["threshold"] = spec.qty_text(threshold)
        out["value"] = f"{value * spec.contract_multiplier:.0f}"  # in the quote asset
    return out


def _flow(spec: InstrumentSpec, flow: TradeFlow, now_ms: int) -> dict[str, Any]:
    return {
        "since": None if flow.first_ms is None else iso(flow.first_ms),
        "buy": spec.qty_text(flow.buy),
        "sell": spec.qty_text(flow.sell),
        "cvd": _signed(spec, flow.cvd),
        "delta_percent": _percent(flow.cvd, flow.buy + flow.sell),
        "trades": flow.count,
        "complete": flow.complete,
        "missing_trades": flow.missing,
        "interruptions": flow.interruptions,
        "duplicates": flow.duplicates,
        "bars": [_row(spec, row) for row in flow.series(MINUTE, 30, now_ms)],
        "recent": [_trade(spec, t) for t in list(flow.trades)[-15:][::-1]],
    }
