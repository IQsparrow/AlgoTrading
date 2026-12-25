"""Delta, cumulative volume delta (CVD) and large trades from trade prints.

Delta is buy volume minus sell volume, where the side is the aggressor's. All intervals come from
the same trades, kept as one-second and one-minute buckets, so a long bar always equals the short
bars inside it.

The venue numbers its trades one after another. A jump in the numbers is therefore the exact count
of trades that never arrived. They are counted, their place in time is kept as a hole, and every
figure that covers a hole says so. Nothing is filled in.
"""

from __future__ import annotations

from bisect import bisect_left, insort
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from app.orderflow.types import TradePrint

SECOND = 1_000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE
DAY = 24 * HOUR
INTERVALS = {
    "1s": SECOND,
    "5s": 5 * SECOND,
    "15s": 15 * SECOND,
    "30s": 30 * SECOND,
    "1m": MINUTE,
    "3m": 3 * MINUTE,
    "5m": 5 * MINUTE,
    "15m": 15 * MINUTE,
    "30m": 30 * MINUTE,
    "1h": HOUR,
}
KEEP_SECONDS_MS = 6 * HOUR  # 500 bars of 30 s and the longest window over them
KEEP_MINUTES_MS = 7 * DAY
MAX_WINDOW_SHORT_MS = HOUR  # rolling window for bars under a minute
MAX_WINDOW_MS = DAY
MAX_TRADES = 5_000
MAX_HOLES = 500

LARGE_WINDOW = 2_000  # earlier trades the size is compared with
LARGE_MIN_SAMPLE = 50
LARGE_PERCENT = 99
MAX_LARGE = 500

Reset = Literal["session", "rolling", "start"]


@dataclass(slots=True)
class Bar:
    start_ms: int
    buy: int = 0
    sell: int = 0
    trades: int = 0
    open: int | None = None  # price ticks; None without a trade
    high: int | None = None
    low: int | None = None
    close: int | None = None
    first_id: int = 0
    last_id: int = 0

    @property
    def delta(self) -> int:
        return self.buy - self.sell

    @property
    def volume(self) -> int:
        return self.buy + self.sell

    def add(self, trade: TradePrint) -> None:
        if trade.aggressor == "BUY":
            self.buy += trade.qty
        else:
            self.sell += trade.qty
        price, number = trade.price, trade.trade_id
        self._extend(price, price, price, price, number, number, 1)

    def merge(self, other: Bar) -> None:
        if other.open is None or other.high is None or other.low is None or other.close is None:
            return
        self.buy += other.buy
        self.sell += other.sell
        self._extend(
            other.open,
            other.high,
            other.low,
            other.close,
            other.first_id,
            other.last_id,
            other.trades,
        )

    def _extend(
        self, open_: int, high: int, low: int, close: int, first_id: int, last_id: int, trades: int
    ) -> None:
        # By trade number, not by arrival: a late trade must not become the close.
        if self.open is None or first_id < self.first_id:
            self.open, self.first_id = open_, first_id
        if self.close is None or last_id > self.last_id:
            self.close, self.last_id = close, last_id
        self.high = high if self.high is None else max(self.high, high)
        self.low = low if self.low is None else min(self.low, low)
        self.trades += trades


@dataclass
class Hole:
    """Trades from `first_id` to `last_id` did not arrive, somewhere between the two times."""

    first_id: int
    last_id: int
    start_ms: int
    end_ms: int
    arrived_late: set[int] = field(default_factory=set)
    tries: int = 0  # times it was asked for in the venue's history

    @property
    def left(self) -> int:
        return self.last_id - self.first_id + 1 - len(self.arrived_late)


@dataclass(frozen=True)
class LargeTrade:
    trade: TradePrint
    threshold: int  # the size it had to exceed, from earlier trades only


@dataclass(frozen=True)
class Row:
    bar: Bar
    complete: bool  # no hole in the bar, and the feed ran for all of it
    forming: bool  # the bar has not ended yet
    cvd: int
    cvd_complete: bool  # no hole since the CVD's own starting point


class _Buckets:
    """Bars of one base length."""

    def __init__(self, length_ms: int, keep_ms: int) -> None:
        self.length_ms = length_ms
        self.keep_ms = keep_ms
        self.bars: dict[int, Bar] = {}
        self.pruned_to = 0  # nothing before this is kept any more

    def add(self, trade: TradePrint) -> None:
        start = trade.exchange_ts_ms - trade.exchange_ts_ms % self.length_ms
        if start < self.pruned_to:
            return
        bar = self.bars.get(start)
        if bar is None:
            bar = self.bars[start] = Bar(start)
            limit = start - self.keep_ms
            while (oldest := next(iter(self.bars))) < limit:
                del self.bars[oldest]
                self.pruned_to = max(self.pruned_to, limit)
        bar.add(trade)


class _Running:
    """CVD since the feed began, at any moment, from sorted buckets."""

    def __init__(self, buckets: _Buckets, total: int) -> None:
        self.bars = sorted(buckets.bars.values(), key=lambda bar: bar.start_ms)
        self.starts = [bar.start_ms for bar in self.bars]
        value = total - sum(bar.delta for bar in self.bars)  # what older, dropped bars held
        self.values = [value]
        for bar in self.bars:
            value += bar.delta
            self.values.append(value)

    def at(self, moment_ms: int) -> int:
        return self.values[bisect_left(self.starts, moment_ms)]


class TradeFlow:
    def __init__(
        self, keep_seconds_ms: int = KEEP_SECONDS_MS, keep_minutes_ms: int = KEEP_MINUTES_MS
    ) -> None:
        self._seconds = _Buckets(SECOND, keep_seconds_ms)
        self._minutes = _Buckets(MINUTE, keep_minutes_ms)
        self.trades: deque[TradePrint] = deque(maxlen=MAX_TRADES)
        self.large: deque[LargeTrade] = deque(maxlen=MAX_LARGE)
        self.holes: deque[Hole] = deque(maxlen=MAX_HOLES)
        self.buy = 0
        self.sell = 0
        self.count = 0
        self.missing = 0  # trades that never arrived
        self.duplicates = 0
        self.late = 0
        self.interruptions = 0
        self.first_ms: int | None = None
        self.last_id: int | None = None
        self._last_ms = 0
        self._down = False  # the stream dropped and no trade has come since
        self._resume: tuple[int, int, int] | None = None
        self._sizes: deque[int] = deque()
        self._sorted_sizes: list[int] = []

    @property
    def cvd(self) -> int:
        return self.buy - self.sell

    @property
    def down(self) -> bool:
        """The stream dropped and no trade has come since: what is missing is not known yet."""
        return self._down

    @property
    def complete(self) -> bool:
        return self.missing == 0 and not self._down

    def interrupted(self) -> None:
        """The stream dropped. The number of the next trade will tell what was lost."""
        if self.count and not self._down:  # a second failed reconnect is the same outage
            self.interruptions += 1
            self._down = True

    def resume(self, last_id: int, last_ms: int, most: int) -> None:
        """Before the first trade: an earlier run ended with trade `last_id`. The trades since then
        count as missing, unless there are more than `most`; then this run begins on its own."""
        if self.last_id is None:
            self._resume = (last_id, last_ms, most)

    def renumbered(self) -> None:
        """The next trade begins a new count. Only the mock does that, at each of its starts."""
        self.last_id = None

    def add(self, trade: TradePrint, live: bool = True) -> bool:
        """False for a trade already counted. Not `live`: fetched from the venue's history, so it
        fills a hole but is no news for the tape or for the size of large trades."""
        number, at = trade.trade_id, trade.exchange_ts_ms
        if self._resume is not None:
            last_id, last_ms, most = self._resume
            self._resume = None
            if last_id < number <= last_id + most + 1:
                self.last_id, self._last_ms = last_id, last_ms
        if self.last_id is None or number > self.last_id:
            if self.last_id is not None and number > self.last_id + 1:
                self.holes.append(Hole(self.last_id + 1, number - 1, self._last_ms, at))
                self.missing += number - self.last_id - 1
            self.last_id, self._last_ms, self._down = number, at, False
        elif not self._fills_a_hole(number):
            self.duplicates += 1
            return False
        self._seconds.add(trade)
        self._minutes.add(trade)
        if trade.aggressor == "BUY":
            self.buy += trade.qty
        else:
            self.sell += trade.qty
        self.count += 1
        self.first_ms = at if self.first_ms is None else min(self.first_ms, at)
        if live:
            self.trades.append(trade)
            self._judge_size(trade)
        return True

    def _fills_a_hole(self, number: int) -> bool:
        for hole in self.holes:
            if hole.first_id <= number <= hole.last_id and number not in hole.arrived_late:
                hole.arrived_late.add(number)
                if not hole.left:
                    self.holes.remove(hole)
                self.missing -= 1
                self.late += 1
                return True
        return False

    def _judge_size(self, trade: TradePrint) -> None:
        """Large: above the 99th percentile of the trades before it. Equal sizes are not large."""
        known = self._sorted_sizes
        if len(known) >= LARGE_MIN_SAMPLE:
            threshold = known[(LARGE_PERCENT * len(known) + 99) // 100 - 1]  # nearest rank
            if trade.qty > threshold:
                self.large.append(LargeTrade(trade, threshold))
        insort(known, trade.qty)
        self._sizes.append(trade.qty)
        if len(self._sizes) > LARGE_WINDOW:
            del known[bisect_left(known, self._sizes.popleft())]

    def _whole(self, start_ms: int, end_ms: int, known_from: int) -> bool:
        """True when the feed covered [start, end) and no trade is missing in it."""
        if start_ms < known_from or (self._down and end_ms > self._last_ms):
            return False
        return not any(h.start_ms < end_ms and h.end_ms >= start_ms for h in self.holes)

    def covers(self, start_ms: int, end_ms: int) -> bool:
        """True when every trade between the two times was seen."""
        if self.first_ms is None:
            return False
        return self._whole(start_ms, end_ms, max(self.first_ms, self._minutes.pruned_to))

    def series(
        self,
        interval_ms: int,
        limit: int,
        now_ms: int,
        reset: Reset = "start",
        window_ms: int = HOUR,
    ) -> list[Row]:
        """The last `limit` bars up to `now_ms` (the venue's time), oldest first. Quiet bars are
        there with zero volume. The CVD is the value at the end of each bar.

        `session` starts at 00:00 UTC, the venue's day; `rolling` covers the last `window_ms`;
        `start` runs since the feed began."""
        if self.first_ms is None:
            return []
        buckets = self._minutes if interval_ms >= MINUTE else self._seconds
        running = _Running(buckets, self.cvd)
        by_minute = running if buckets is self._minutes else _Running(self._minutes, self.cvd)

        newest = max(now_ms, self._last_ms)
        newest -= newest % interval_ms
        earliest = max(self.first_ms, buckets.pruned_to)
        first = max(newest - (limit - 1) * interval_ms, earliest - earliest % interval_ms)
        bars = {start: Bar(start) for start in range(first, newest + 1, interval_ms)}
        for bar in running.bars[bisect_left(running.starts, first) :]:
            bars[bar.start_ms - bar.start_ms % interval_ms].merge(bar)

        known_from = max(self.first_ms, buckets.pruned_to)
        rows = []
        for start, bar in bars.items():
            end = start + interval_ms
            if reset == "session":
                origin = start - start % DAY
                before = by_minute.at(origin) if origin > self.first_ms else 0
            elif reset == "rolling":
                origin = end - window_ms
                before = running.at(origin)
            else:
                origin, before = self.first_ms, 0
            floor = self.first_ms if reset != "rolling" else known_from
            rows.append(
                Row(
                    bar=bar,
                    complete=self._whole(start, end, known_from),
                    forming=end > now_ms,
                    cvd=running.at(end) - before,
                    cvd_complete=self._whole(origin, end, floor),
                )
            )
        return rows
