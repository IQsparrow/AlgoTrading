"""The one Indian order-flow feed this backend process runs. It starts when the owner asks for it,
and again after a restart if the owner left it running. It never changes its source by itself: an
Upstox feed that fails says so and does not turn into simulated numbers.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.service import credentials_of
from app.brokers.upstox import BROKER_ID
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.time import IST
from app.db.models import ROLE_OWNER, BrokerConnection, User
from app.india_orderflow import watchlist
from app.india_orderflow.collector import BACKOFF_SECONDS, Collector, Follow, clock_open
from app.india_orderflow.instruments import Listing, Watch, read_upstox_rows
from app.india_orderflow.providers.base import Capabilities, FeedError, Provider
from app.india_orderflow.providers.mock import (
    SIMULATED,
    SIMULATED_DEEP,
    SimulatedIndia,
    simulated_listing,
)
from app.india_orderflow.providers.upstox import (
    UPSTOX_PLUS,
    UPSTOX_STANDARD,
    UpstoxProvider,
    fetch_contract_rows,
)

log = logging.getLogger(__name__)

RENEW_AT = clock_time(8, 0)  # IST: after the day's contract file, before the market opens
QUIET_SECONDS = 30.0  # five contracts silent this long in market hours: a dead connection


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def _today() -> date:
    return datetime.now(IST).date()


def seconds_to_renewal(now: datetime) -> float:
    """Until the next 08:00 in India, when the contracts and the token are read again."""
    here = now.astimezone(IST)
    day = here.date() if here.time() < RENEW_AT else here.date() + timedelta(days=1)
    return (IST.localize(datetime.combine(day, RENEW_AT)) - here).total_seconds()


@dataclass(frozen=True)
class Token:
    """Hidden from repr, so it cannot reach a log by accident."""

    value: str
    plus: bool = False

    def __repr__(self) -> str:
        return "Token(hidden)"


class NoToken(RuntimeError):
    """No usable Upstox token is saved. The text says what to do."""


def token_of(db: Session, user_id: str) -> Token:
    """The Upstox token this owner saved in Settings, Connections."""
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.role != ROLE_OWNER:
        raise NoToken("The user who started this feed is no longer an active owner.")
    connection = db.scalar(
        select(BrokerConnection)
        .where(BrokerConnection.user_id == user_id, BrokerConnection.broker_id == BROKER_ID)
        .order_by(BrokerConnection.created_at.desc())
        .limit(1)
    )
    if connection is None:
        raise NoToken("No Upstox token is saved. Add it in Settings, Connections, Brokers.")
    try:
        saved = credentials_of(connection)
    except AppError as exc:
        raise NoToken(exc.message) from None
    return Token(saved.get("access_token").strip(), saved.get("plan") == "plus")


def _sessions() -> Session:
    from app.db.base import SessionLocal

    session: Session = SessionLocal()
    return session


async def _upstox_listing(watches: Sequence[Watch]) -> Listing:
    """Upstox has one contract file for each exchange; only the needed ones are read."""
    names: dict[str, set[str]] = {}
    for watch in watches:
        names.setdefault(watch.exchange, set()).add(watch.underlying)

    async def read(exchange: str) -> Listing:
        rows = await fetch_contract_rows(exchange)
        return await asyncio.to_thread(read_upstox_rows, rows, names[exchange])

    found = await asyncio.gather(*map(read, names))
    return Listing(
        "upstox",
        {cid: contract for part in found for cid, contract in part.contracts.items()},
        {cid: key for part in found for cid, key in part.keys.items()},
        sum(part.skipped for part in found),
    )


async def _simulated_listing(watches: Sequence[Watch]) -> Listing:
    return simulated_listing(_today(), {watch.underlying: watch.exchange for watch in watches})


SOURCES: dict[str, Capabilities] = {
    "upstox": UPSTOX_STANDARD,
    "simulated": SIMULATED,
    "simulated_deep": SIMULATED_DEEP,
}


class IndiaFlowService:
    def __init__(self) -> None:
        self.source: str | None = None
        self.user_id = ""  # whose token the feed uses: its data is shown to nobody else
        self.collector: Collector | None = None
        self.problem = ""  # why there is no collector, or why it ended
        self.not_listed: list[str] = []  # on the watch list, but not in today's contract file
        self.sessions: Callable[[], Session] = _sessions
        self.listings: dict[str, Callable[[Sequence[Watch]], Awaitable[Listing]]] = {
            "upstox": _upstox_listing,
            "simulated": _simulated_listing,
            "simulated_deep": _simulated_listing,
        }
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self, source: str, user_id: str) -> None:
        """Idempotent for the feed that runs; another source or user replaces it."""
        async with self._lock:
            if self.running and (self.source, self.user_id) == (source, user_id):
                return
            await self._stop()
            self._begin(source, user_id)

    async def reload(self, user_id: str) -> None:
        """The watch list of this user changed: their running feed starts again with it."""
        async with self._lock:
            source = self.source
            if not self.running or source is None or self.user_id != user_id:
                return
            await self._stop()
            self._begin(source, user_id)

    def _begin(self, source: str, user_id: str) -> None:
        self.source, self.user_id = source, user_id
        self._task = asyncio.create_task(self._run(source, user_id))

    async def stop(self) -> None:
        async with self._lock:
            await self._stop()

    async def _stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = self.collector = self.source = None
        self.user_id = self.problem = ""
        self.not_listed = []

    async def _run(self, source: str, user_id: str) -> None:
        """One collector a day: contracts expire, and the saved token may have changed."""
        attempt = 0
        while True:
            try:
                build = await self._provider(source, user_id)
                watches = await asyncio.to_thread(self._watches, user_id)
                listing = await self.listings[source](watches)
            except NoToken as exc:
                self.collector, self.problem = None, str(exc)
                return
            except FeedError as exc:
                self.collector = None
                self.problem = f"The contract list could not be read, trying again: {exc}"
                await self.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
                attempt += 1
                continue
            attempt, self.problem = 0, ""
            listed = {contract.underlying for contract in listing.contracts.values()}
            self.not_listed = [w.underlying for w in watches if w.underlying not in listed]
            self.collector = self._collector(build, Follow(listing, watches, _today), source)
            feed = asyncio.create_task(self.collector.run())
            try:
                wait = seconds_to_renewal(datetime.now(UTC))
                done, _ = await asyncio.wait({feed}, timeout=wait)
            finally:
                feed.cancel()
                await asyncio.gather(feed, return_exceptions=True)
            if done:  # it ends by itself only when a retry cannot help
                error = None if feed.cancelled() else feed.exception()
                if error is not None:  # the type only: the text could quote what it was reading
                    log.error("the Indian order-flow feed failed (%s)", type(error).__name__)
                    self.problem = f"The feed stopped on a fault ({type(error).__name__})."
                return

    def _watches(self, user_id: str) -> list[Watch]:
        with self.sessions() as db:
            return watchlist.load(db, user_id)[0]

    async def _provider(
        self, source: str, user_id: str
    ) -> Callable[[Callable[[], float | None]], Provider]:
        if SOURCES[source].simulated:
            return lambda _: SimulatedIndia(now_ms=now_ms, capabilities=SOURCES[source])

        def read() -> Token:
            with self.sessions() as db:
                return token_of(db, user_id)

        token = await asyncio.to_thread(read)
        plan = UPSTOX_PLUS if token.plus else UPSTOX_STANDARD
        return lambda quiet: UpstoxProvider(
            token.value, now_ms=now_ms, capabilities=plan, quiet_seconds=quiet
        )

    def _collector(
        self,
        build: Callable[[Callable[[], float | None]], Provider],
        follow: Follow,
        source: str,
    ) -> Collector:
        settings = get_settings()

        def quiet() -> float | None:
            """Silence means a dead connection only while something should be trading."""
            lines = collector.lines.values()
            trading = any(collector.is_open(line.contract, now_ms()) for line in lines)
            return QUIET_SECONDS if trading else None

        collector = Collector(
            build(quiet),
            now_ms=now_ms,
            stale_ms=settings.indian_orderflow_stale_seconds * 1000,
            max_instruments=settings.indian_orderflow_max_instruments,
            follow=follow,
            market_open=(lambda _: True) if SOURCES[source].simulated else clock_open,
        )
        return collector

    def is_mine(self, user_id: str) -> bool:
        """Another owner's data stays theirs (Upstox's data terms). Made-up data is anybody's."""
        made_up = self.source is None or SOURCES[self.source].simulated
        return made_up or self.user_id == user_id

    def collector_for(self, user_id: str) -> Collector | None:
        return self.collector if self.is_mine(user_id) else None

    def view(self, user_id: str) -> dict[str, Any]:
        """What this user may see."""
        mine, collector = self.is_mine(user_id), self.collector_for(user_id)
        health = None if collector is None else collector.view()
        return {
            "running": self.running,
            "source": self.source,
            "mine": mine,
            "problem": self.problem if mine else "",
            "not_listed": self.not_listed if mine else [],
            "health": health,
        }


_service: IndiaFlowService | None = None


def get_service() -> IndiaFlowService:
    global _service
    if _service is None:
        _service = IndiaFlowService()
    return _service
