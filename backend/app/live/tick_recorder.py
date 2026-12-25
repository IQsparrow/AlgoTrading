"""Tick recorder (C-5, D134; spec docs/16 section 10).

The broker's feed sends updates, not every trade. Each time an instrument's day volume grows, the
growth is one recorded print at the last price. Its side is an estimate (`classify`). Recording
needs the live feed and happens only inside the cash session; nothing here can place an order.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core import sessions
from app.db.models import Instrument, MarketTick, TickRecording
from app.live.quotes import Quote

FLUSH_SECONDS = 2.0
TARGET_REFRESH_SECONDS = 10.0
GAP_SECONDS = 60  # no update at all for this long: the next volume jump has no usable time
HOLDER = "tick-recorder"
BUY, SELL, UNKNOWN = "B", "S", "N"

Key = tuple[str, str]  # (broker exchange code, broker instrument token)


def classify(
    price: Decimal,
    prev_price: Decimal | None,
    prev_bid: Decimal | None,
    prev_ask: Decimal | None,
    prev_side: str,
) -> str:
    """Which side started the trade. At or above the ask it met: a buyer. At or below the bid: a
    seller. Between them: a higher price than the last trade is a buyer, a lower one a seller, and
    the same price keeps the last side."""
    if prev_ask is not None and price >= prev_ask:
        return BUY
    if prev_bid is not None and price <= prev_bid:
        return SELL
    if prev_price is not None and price > prev_price:
        return BUY
    if prev_price is not None and price < prev_price:
        return SELL
    return prev_side


@dataclass
class _Last:
    volume: Decimal | None
    price: Decimal | None
    bid: Decimal | None
    ask: Decimal | None
    side: str
    seen_at: datetime


class TickRecorder:
    def __init__(self, is_open: Callable[[datetime], bool] = sessions.is_market_open) -> None:
        self._is_open = is_open
        self._lock = threading.Lock()
        self._targets: dict[Key, str] = {}  # feed key -> instrument id
        self._last: dict[Key, _Last] = {}
        self._buffer: list[dict[str, Any]] = []
        self.recorded = 0
        self.gaps = 0
        self.last_tick_at: datetime | None = None
        self.last_error = ""

    def set_targets(self, targets: dict[Key, str]) -> None:
        with self._lock:
            self._targets = dict(targets)
            for key in [k for k in self._last if k not in targets]:
                del self._last[key]

    def targets(self) -> dict[Key, str]:
        with self._lock:
            return dict(self._targets)

    def on_quote(self, quote: Quote) -> None:
        """Called after every stored quote. Cheap for instruments that are not recorded."""
        key = (quote.exchange, quote.token)
        instrument_id = self._targets.get(key)
        if instrument_id is None:
            return
        now = quote.received_at
        with self._lock:
            last = self._last.get(key)
            fresh = _Last(quote.volume, quote.ltp, quote.bid, quote.ask, UNKNOWN, now)
            if last is not None:
                fresh.side = last.side
            self._last[key] = fresh
            if last is None or last.volume is None or quote.volume is None or quote.ltp is None:
                return
            if (now - last.seen_at).total_seconds() > GAP_SECONDS:
                self.gaps += 1  # the feed was away: start again from this volume
                return
            grown = quote.volume - last.volume
            if grown <= 0 or not self._is_open(now):
                return  # no trade, a new day's counter, or outside the session
            fresh.side = classify(quote.ltp, last.price, last.bid, last.ask, last.side)
            self._buffer.append(
                {
                    "instrument_id": instrument_id,
                    "ts_utc": now,
                    "price": quote.ltp,
                    "qty": int(grown),
                    "side": fresh.side,
                    "bid": last.bid,
                    "ask": last.ask,
                }
            )
            self.recorded += 1
            self.last_tick_at = now

    def drain(self) -> list[dict[str, Any]]:
        with self._lock:
            rows, self._buffer = self._buffer, []
        return rows

    def flush(self, db: Session) -> int:
        rows = self.drain()
        if rows:
            db.execute(insert(MarketTick), rows)
            db.commit()
        return len(rows)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "instruments": len(self._targets),
                "recorded": self.recorded,
                "gaps": self.gaps,
                "last_tick_at": None
                if self.last_tick_at is None
                else self.last_tick_at.isoformat(),
                "last_error": self.last_error,
            }


_recorder = TickRecorder()


def get_tick_log() -> TickRecorder:
    return _recorder


def recorded_targets(db: Session, exchange_of: Callable[[Instrument], str]) -> dict[Key, str]:
    """The feed key of every recorded instrument that has a broker token."""
    rows = db.scalars(
        select(Instrument).join(TickRecording, TickRecording.instrument_id == Instrument.id)
    ).all()
    return {
        (exchange_of(inst), inst.instrument_token): inst.id
        for inst in rows
        if inst.instrument_token
    }


async def run_tick_log(stop: asyncio.Event, session_factory: Callable[[], Session]) -> None:
    """Keep the recorded instruments subscribed and write their prints, until `stop`."""
    from app.live.quote_subscriptions import get_quote_subscription_manager
    from app.live.runtime import get_runtime

    recorder = get_tick_log()

    def step(refresh: bool) -> None:
        with session_factory() as db:
            if refresh:
                runtime = get_runtime()
                stack = runtime.stack
                targets = {} if stack is None else recorded_targets(db, stack.exchange_of)
                recorder.set_targets(targets)
                manager = get_quote_subscription_manager(
                    runtime.settings.live_max_subscriptions, runtime.feed
                )
                manager.hold(HOLDER, sorted(targets))
            recorder.flush(db)

    since_refresh = TARGET_REFRESH_SECONDS
    while not stop.is_set():
        refresh = since_refresh >= TARGET_REFRESH_SECONDS
        try:
            await asyncio.to_thread(step, refresh)
            recorder.last_error = ""
        except Exception as exc:  # a database or broker hiccup must not end the recording
            recorder.last_error = type(exc).__name__
        since_refresh = FLUSH_SECONDS if refresh else since_refresh + FLUSH_SECONDS
        try:
            await asyncio.wait_for(stop.wait(), timeout=FLUSH_SECONDS)
        except TimeoutError:
            pass
    try:
        await asyncio.to_thread(step, False)  # the last prints before shutdown
    except Exception as exc:
        recorder.last_error = type(exc).__name__
