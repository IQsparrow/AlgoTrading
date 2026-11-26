"""Minute bars from live ticks (D82, D83). A minute is final once it ends.

A minute with no trade is carried at the prior close (flagged CARRY, zero volume) only when the
feed produced a message during that minute. Without a message the minute is a gap and no bar is
written, so an outage never shows up as flat prices.

Quote snapshots are taken as of the end of each minute: the latest quote received before that
instant. A quote that arrives after the minute ends never changes that minute's snapshot.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN, is_trading_day
from app.core.time import as_utc, to_ist

MINUTE = timedelta(minutes=1)
MAX_STEPS_PER_CALL = 400
QUOTE_HISTORY = timedelta(minutes=3)


def is_session_minute(minute_start: datetime) -> bool:
    ist = to_ist(minute_start)
    return is_trading_day(ist.date()) and SESSION_OPEN <= ist.time() < SESSION_CLOSE


@dataclass(frozen=True)
class ClosedMinute:
    ts_utc: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    carried: bool
    bid: Decimal | None
    ask: Decimal | None
    quote_at: datetime | None


@dataclass
class _Building:
    start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    first_volume: Decimal | None
    last_volume: Decimal | None


class MinuteBuilder:
    """One per live instrument. Feed it quotes and trades in arrival order."""

    def __init__(self) -> None:
        self._building: _Building | None = None
        self._cursor: datetime | None = None  # first minute start not yet closed
        self._last_close: Decimal | None = None
        self._quotes: deque[tuple[datetime, Decimal | None, Decimal | None]] = deque()
        self._alive_at: datetime | None = None

    def feed_alive(self, at: datetime) -> None:
        self._alive_at = as_utc(at)

    def on_quote(self, at: datetime, bid: Decimal | None, ask: Decimal | None) -> None:
        when = as_utc(at)
        self.feed_alive(when)
        if bid is None and ask is None:
            return
        self._quotes.append((when, bid, ask))
        while len(self._quotes) > 1 and self._quotes[0][0] < when - QUOTE_HISTORY:
            self._quotes.popleft()

    def on_trade(self, at: datetime, ltp: Decimal, volume: Decimal | None) -> list[ClosedMinute]:
        when = as_utc(at)
        closed = self.close_due(when)
        minute = when.replace(second=0, microsecond=0)
        if not is_session_minute(minute):
            return closed
        if self._cursor is None:
            self._cursor = minute
        building = self._building
        if building is None or building.start != minute:
            if building is not None and building.start > minute:
                return closed  # out of order: the later minute already started
            building = _Building(minute, ltp, ltp, ltp, ltp, volume, volume)
            self._building = building
        building.high = max(building.high, ltp)
        building.low = min(building.low, ltp)
        building.close = ltp
        if volume is not None:
            building.last_volume = volume
            if building.first_volume is None:
                building.first_volume = volume
        return closed

    def close_due(self, now: datetime) -> list[ClosedMinute]:
        """Close every minute that has ended by `now`. Safe to call repeatedly."""
        now = as_utc(now)
        limit = now.replace(second=0, microsecond=0) - MINUTE
        if self._cursor is None and self._building is not None:
            self._cursor = self._building.start
        closed: list[ClosedMinute] = []
        steps = 0
        while self._cursor is not None and self._cursor <= limit and steps < MAX_STEPS_PER_CALL:
            steps += 1
            minute = self._cursor
            self._cursor = minute + MINUTE
            if not is_session_minute(minute):
                continue
            building = self._building
            if building is not None and building.start == minute:
                closed.append(self._finish(building))
                self._building = None
                self._last_close = building.close
            elif self._last_close is not None and self._alive_during(minute):
                closed.append(self._carry(minute))
        return closed

    def _alive_during(self, minute: datetime) -> bool:
        return self._alive_at is not None and minute <= self._alive_at < minute + MINUTE

    def _quote_before(
        self, end: datetime
    ) -> tuple[Decimal | None, Decimal | None, datetime | None]:
        for at, bid, ask in reversed(self._quotes):
            if at < end:
                return bid, ask, at
        return None, None, None

    def _finish(self, building: _Building) -> ClosedMinute:
        bid, ask, quote_at = self._quote_before(building.start + MINUTE)
        volume = Decimal(0)
        if (
            building.first_volume is not None
            and building.last_volume is not None
            and building.last_volume >= building.first_volume
        ):
            volume = building.last_volume - building.first_volume
        return ClosedMinute(
            ts_utc=building.start,
            open=building.open,
            high=building.high,
            low=building.low,
            close=building.close,
            volume=volume,
            carried=False,
            bid=bid,
            ask=ask,
            quote_at=quote_at,
        )

    def _carry(self, minute: datetime) -> ClosedMinute:
        close = self._last_close
        assert close is not None
        bid, ask, quote_at = self._quote_before(minute + MINUTE)
        return ClosedMinute(
            ts_utc=minute,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=Decimal(0),
            carried=True,
            bid=bid,
            ask=ask,
            quote_at=quote_at,
        )
