"""Keeps one provider connected and one book per contract, and says how healthy the feed is.

One event loop owns everything here, so no lock is needed. After any break of the connection
every book is dropped: what happened in between is not known, and nothing is filled in.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.core import sessions
from app.india_orderflow.book import Book
from app.india_orderflow.events import (
    BookChange,
    BookPicture,
    Contract,
    Event,
    FeedStatus,
    Quality,
    Tick,
    Trade,
)
from app.india_orderflow.heatmap import Heatmap, keep_minutes
from app.india_orderflow.instruments import Listing, Watch, at_the_money, resolve
from app.india_orderflow.providers.base import (
    DepthMode,
    FeedError,
    PlanEnded,
    Provider,
    RateLimited,
    Subscription,
    TokenEnded,
    plan_depth,
)
from app.india_orderflow.validation import FeedCheck
from app.orderflow.quality import QualityLog

BACKOFF_SECONDS = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0)
RATE_WINDOW_MS = 60_000
CLOSED_STATES = frozenset({"NORMAL_CLOSE", "CLOSING_START", "CLOSING_END"})


class State(StrEnum):
    STOPPED = "STOPPED"
    CONNECTING = "CONNECTING"
    LIVE = "LIVE"
    RECONNECTING = "RECONNECTING"
    TOKEN_ENDED = "TOKEN_ENDED"
    PLAN_ENDED = "PLAN_ENDED"


def clock_open(now_ms: int) -> bool:
    return sessions.is_market_open(datetime.fromtimestamp(now_ms / 1000, UTC))


@dataclass
class Line:
    """One contract on the feed."""

    contract: Contract
    key: str
    mode: DepthMode
    book: Book
    heat: Heatmap
    check: FeedCheck = field(default_factory=FeedCheck)
    tick: Tick | None = None
    last_ms: int | None = None
    delay_ms: int | None = None  # our clock minus the provider's, on the latest message
    ticks: int = 0
    books: int = 0
    invalid: int = 0
    trades: int = 0
    trades_with_side: int = 0
    recent: deque[int] = field(default_factory=deque)  # arrival times of the last minute


class Follow:
    """Turns the owner's watch list into contracts, and notices when the strike at the money
    moved. The new strikes are added and the old ones stay, so a recording has no holes; only the
    limit on contracts can push one out, and it is then named in `left_out`."""

    def __init__(self, listing: Listing, watches: Sequence[Watch], today: Callable[[], date]):
        self.listing = listing
        self.watches = list(watches)
        self._today = today
        self._spots: dict[str, Decimal] = {}
        self._middle: dict[str, Decimal | None] = {}
        self._strikes: dict[str, list[Decimal]] = {}

    def wanted(self) -> list[tuple[Contract, str]]:
        found = resolve(self.listing, self.watches, self._today(), self._spots)
        return [(contract, self.listing.key(contract.id)) for contract in found]

    def spot(self, contract: Contract, price_ticks: int) -> bool:
        """A new price of an index or stock. True when other strikes are now at the money."""
        underlying = contract.underlying
        self._spots[underlying] = price_ticks * contract.tick_size
        if underlying not in self._strikes:
            expiries = self.listing.option_expiries(underlying, self._today())
            chain = self.listing.options(underlying, expiries[0]) if expiries else {}
            self._strikes[underlying] = list(chain)
        middle = at_the_money(self._strikes[underlying], self._spots[underlying])
        moved = underlying not in self._middle or middle != self._middle[underlying]
        self._middle[underlying] = middle
        return moved


class Collector:
    def __init__(
        self,
        provider: Provider,
        *,
        now_ms: Callable[[], int],
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        stale_ms: int = 5000,
        max_instruments: int = 20,
        market_open: Callable[[int], bool] = clock_open,
        follow: Follow | None = None,
    ) -> None:
        self.provider = provider
        self.capabilities = provider.capabilities
        self.now_ms = now_ms
        self._sleep = sleep
        self._stale_ms = stale_ms
        self._max_instruments = max_instruments
        self._market_open = market_open
        self._follow = follow
        self._refollow = follow is not None
        self.state = State.STOPPED
        self.reason = ""
        self.lines: dict[str, Line] = {}  # by contract id, in the owner's order
        self.left_out: list[str] = []  # wanted, but over a limit
        self.market: dict[str, str] = {}
        self.reconnects = 0
        self.last_ms: int | None = None
        self.max_delay_ms: int | None = None
        self.quality = QualityLog()
        self.listeners: list[Callable[[Event], None]] = []  # the recorder, later

    # ------------------------------------------------------------------ what to stream

    async def watch(self, wanted: Sequence[tuple[Contract, str]]) -> None:
        """The contracts to stream, most important first, each with the provider's key. Ones
        already streaming stay; the deepest book goes to the top of the list."""
        order = {contract.id: (contract, key) for contract, key in wanted}
        for line in self.lines.values():
            order.setdefault(line.contract.id, (line.contract, line.key))
        ranked = list(order)
        plan, over = plan_depth(self.capabilities, ranked[: self._max_instruments])
        self.left_out = over + ranked[self._max_instruments :]
        lines: dict[str, Line] = {}
        for contract_id, mode in plan.items():
            contract, key = order[contract_id]
            known = self.lines.get(contract_id)
            if known is None or known.mode != mode:  # a new depth is a new book
                known = Line(
                    contract,
                    key,
                    mode,
                    Book(self.capabilities.book_mode, mode.levels),
                    Heatmap(keep_minutes(mode.levels)),
                )
            lines[contract_id] = known
        self.lines = lines
        await self.provider.set_subscriptions(
            [Subscription(line.contract, line.key, line.mode) for line in lines.values()]
        )

    # ------------------------------------------------------------------ running

    async def run(self) -> None:
        """Until cancelled, or until the token or the plan has ended."""
        attempt = 0
        self.state, self.reason = State.CONNECTING, ""
        try:
            while True:
                wait = 0.0
                try:
                    if self._refollow:
                        await self._apply_follow()
                    async for event in self.provider.events():
                        if self.state is not State.LIVE:
                            self.state, self.reason, attempt = State.LIVE, "", 0
                            self.quality.end("disconnect", self.now_ms())
                        self.take(event)
                        if self._refollow:
                            await self._apply_follow()
                    raise FeedError("the feed ended")
                except (TokenEnded, PlanEnded) as exc:
                    ended = State.TOKEN_ENDED if isinstance(exc, TokenEnded) else State.PLAN_ENDED
                    self._broken(str(exc), ended)
                    return
                except RateLimited as exc:
                    wait = exc.retry_after
                    self._broken(str(exc), State.RECONNECTING)
                except FeedError as exc:
                    self._broken(str(exc), State.RECONNECTING)
                backoff = BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
                attempt += 1
                await self._sleep(max(backoff, wait))
        finally:
            if self.state not in (State.TOKEN_ENDED, State.PLAN_ENDED):
                self._broken("the feed was stopped", State.STOPPED)
            await self.provider.close()

    async def _apply_follow(self) -> None:
        self._refollow = False
        if self._follow is not None:
            await self.watch(self._follow.wanted())

    def _broken(self, reason: str, state: State) -> None:
        now = self.now_ms()
        if self.state is State.LIVE and state is State.RECONNECTING:
            self.reconnects += 1  # a live connection broke; failed attempts are not counted
        self.quality.begin("disconnect", reason, now)
        self.state, self.reason = state, reason
        for line in self.lines.values():
            self.settle(line, now)
            line.book.drop(reason)

    def take(self, event: Event) -> None:
        """One event from the provider. Synchronous, so a test can feed events directly."""
        now = event.received_ms
        self.last_ms = now
        if isinstance(event, FeedStatus):
            for each in self.lines.values():
                self.settle(each, now)
            self.market.update(event.market)
            self._delay(None, now, event.exchange_ms)
        else:
            line = self.lines.get(event.contract_id)
            if line is None:
                return
            self.settle(line, now)
            line.last_ms = now
            line.recent.append(now)
            while line.recent and line.recent[0] <= now - RATE_WINDOW_MS:
                line.recent.popleft()
            if isinstance(event, Tick):
                self._tick(line, event)
            elif isinstance(event, Trade):
                line.trades += 1
                line.trades_with_side += event.side is not None
            else:
                self._book(line, event, now)
        for listener in self.listeners:
            listener(event)

    def _tick(self, line: Line, tick: Tick) -> None:
        line.ticks += 1
        line.tick = tick
        line.check.tick(tick)
        spot = line.contract.kind in ("INDEX", "EQ") and tick.last_price is not None
        if spot and self._follow is not None and tick.last_price is not None:
            self._refollow |= self._follow.spot(line.contract, tick.last_price)

    def _book(self, line: Line, event: BookPicture | BookChange, now: int) -> None:
        line.books += 1
        if isinstance(event, BookPicture):
            taken = line.book.picture(event)
            if event.side == "BOTH":
                line.check.book(event)
        else:
            taken = line.book.change(event)
        self._delay(line, now, event.exchange_ms)
        if taken:
            self.quality.end(f"book {line.contract.id}", now)
        else:
            line.invalid += 1
            self.quality.begin(f"book {line.contract.id}", line.book.fault, now)

    def _delay(self, line: Line | None, now: int, sent_ms: int | None) -> None:
        if sent_ms is None:
            return
        delay = now - sent_ms
        if line is not None:
            line.delay_ms = delay
        self.max_delay_ms = delay if self.max_delay_ms is None else max(self.max_delay_ms, delay)

    def settle(self, line: Line, now_ms: int) -> None:
        """Brings the heatmap of a contract up to now. Before anything about it changes."""
        if line.contract.kind == "INDEX":
            return
        last_ms = line.last_ms
        line.heat.settle(
            now_ms,
            line.book,
            None if line.tick is None else line.tick.last_price,
            is_open=lambda at: self.is_open(line.contract, at),
            is_stale=lambda at: last_ms is None or at - last_ms > self._stale_ms,
        )

    # ------------------------------------------------------------------ reading

    def is_open(self, contract: Contract, now_ms: int) -> bool:
        """By our clock, unless the provider said this segment has closed (a holiday that is not
        in the app's calendar)."""
        return self._market_open(now_ms) and self.market.get(contract.venue) not in CLOSED_STATES

    def quality_of(self, line: Line, now_ms: int) -> tuple[Quality, str]:
        """The label for what this contract shows now, and why when it is not the best one."""
        if self.state in (State.STOPPED, State.TOKEN_ENDED, State.PLAN_ENDED):
            return Quality.UNKNOWN, self.reason
        if not self.is_open(line.contract, now_ms):
            return Quality.UNKNOWN, "market closed"
        if line.last_ms is None:
            return Quality.UNKNOWN, "nothing received yet"
        if line.contract.kind != "INDEX" and not line.book.usable:  # an index has no book
            return line.book.quality(self.capabilities.best_quality), line.book.fault
        quiet = now_ms - line.last_ms
        if quiet > self._stale_ms:
            return Quality.STALE, f"no message for {quiet // 1000} s"
        if line.contract.kind != "INDEX" and line.book.partial:
            return Quality.PARTIAL, "fewer levels than the feed normally sends"
        return self.capabilities.best_quality, ""

    def view(self, now_ms: int | None = None) -> dict[str, Any]:
        """Feed health: the whole feed, then each contract."""
        now = self.now_ms() if now_ms is None else now_ms
        status = self.provider.status()
        return {
            "state": self.state.value,
            "reason": self.reason,
            "provider": self.capabilities.to_public(),
            "connected": status.connected,
            "messages": status.messages,
            "bytes_received": status.bytes_received,
            "invalid": status.invalid,
            "unknown_keys": status.unknown_keys,
            "modes_seen": sorted(status.modes_seen),
            "problems": list(status.problems),
            "reconnects": self.reconnects,
            "last_message_ms": self.last_ms,
            "max_delay_ms": self.max_delay_ms,
            "market": dict(sorted(self.market.items())),
            "left_out": list(self.left_out),
            "instruments": [self._line_view(line, now) for line in self.lines.values()],
            "faults": [
                {
                    "kind": event.kind,
                    "detail": event.detail,
                    "started_ms": event.started_ms,
                    "ended_ms": event.ended_ms,
                    "state": event.state,
                    "repeats": event.repeats,
                }
                for event in self.quality.latest(50)
            ],
        }

    def _line_view(self, line: Line, now: int) -> dict[str, Any]:
        contract, tick = line.contract, line.tick
        quality, reason = self.quality_of(line, now)
        while line.recent and line.recent[0] <= now - RATE_WINDOW_MS:
            line.recent.popleft()
        last = None if tick is None or tick.last_price is None else tick.last_price
        return {
            "id": contract.id,
            "provider_key": line.key,
            "underlying": contract.underlying,
            "kind": contract.kind,
            "expiry": None if contract.expiry is None else contract.expiry.isoformat(),
            "strike": None if contract.strike is None else str(contract.strike),
            "lot_size": contract.lot_size,
            "tick_size": str(contract.tick_size),
            "depth_mode": line.mode.name,
            "depth_levels": line.mode.levels,
            "heatmap_minutes": line.heat.minutes,
            "quality": quality.value,
            "reason": reason,
            "open": self.is_open(contract, now),
            "last_message_ms": line.last_ms,
            "delay_ms": line.delay_ms,
            "updates_last_minute": len(line.recent),
            "ticks": line.ticks,
            "books": line.books,
            "invalid": line.invalid,
            "trades": line.trades,
            "trades_with_side": line.trades_with_side,
            "last_price": None if last is None else contract.price_text(last),
            "day_volume": None if tick is None else tick.day_volume,
            "open_interest": None if tick is None else tick.open_interest,
            "bid_levels": len(line.book.bids),
            "ask_levels": len(line.book.asks),
            "check": line.check.report(),
        }
