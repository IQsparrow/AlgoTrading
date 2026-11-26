"""Synthetic, deterministic market data. These are NOT real prices.

Used until a real-data adapter can be reached. Every minute is produced by a seeded random walk
keyed on
(symbol, minute), so history is reproducible and the live feed continues the same path. Prices are
Decimal
and rounded to the NSE tick (0.05). Random draws use Python's RNG internally; they are converted to
Decimal
immediately and never used as money values.

Layout:
- 1m bars: the last MINUTE_DAYS completed trading sessions (09:15-15:29 IST, 375 bars/day).
- 1d bars: HISTORY_DAYS trading days. Days inside the 1m window are aggregated from their minutes,
  so the
  daily and intraday series agree.
- Other timeframes: aggregated from 1m bars (same rules as the live feed).
"""
from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN, is_trading_day
from app.core.time import IST, now_utc, to_ist
from app.data.adapters.base import DataAdapter
from app.data.aggregate import aggregate, day_start_utc
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import FetchResult, RawBar
from app.fno.underlyings import resolve_underlying

SOURCE_NAME = "synthetic"
TICK = Decimal("0.05")
HISTORY_DAYS = 250  # trading days of 1d history
MINUTE_DAYS = 10  # trading days with full 1m history
MINUTES_PER_SESSION = 375  # 09:15 .. 15:29 IST
LAST_SESSION_MINUTE = time(15, 29)  # last 1m bar opens here; 15:30 is the close
STEP_SECONDS = 5  # one price step every 5 seconds inside a minute
STEPS_PER_MINUTE = 60 // STEP_SECONDS
MINUTE_STEP_VOL = Decimal("0.0002")  # relative move per 5-second step
DAILY_VOL = Decimal("0.0135")  # relative move per trading day


def _tick(value: Decimal) -> Decimal:
    ticks = (value / TICK).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(ticks * TICK, TICK)


def _shock(rng: random.Random, vol: Decimal) -> Decimal:
    return Decimal(repr(rng.gauss(0.0, float(vol))))


# SYNTHETIC opening levels, keyed by underlying. Placeholders, not market prints. A symbol not
# listed
# here keeps its seeded random level (150..3000). Changing a level changes every synthetic series
# that
# starts from it; existing candles must be regenerated (scripts/regen_synthetic.py).
SEED_LEVELS: dict[str, Decimal] = {
    "NIFTY": Decimal("24000"),
    "BANKNIFTY": Decimal("52000"),
}


def seed_price(symbol: str) -> Decimal:
    if symbol in SEED_LEVELS:
        return SEED_LEVELS[symbol]
    rng = random.Random(f"{symbol}|open")
    return Decimal(rng.randint(150, 3000))


def minute_path(symbol: str, minute_start: datetime, prev_close: Decimal, steps: int) -> RawBar:
    """OHLCV of one minute after `steps` price steps. The same inputs always give the same bar,
    and a shorter path is a prefix of a longer one (used for the forming minute)."""
    minute_utc = minute_start.astimezone(UTC)
    rng = random.Random(f"{symbol}|{minute_utc.isoformat()}")
    price = prev_close
    high = low = prev_close
    volume = Decimal(0)
    for _ in range(steps):
        price = _tick(price * (Decimal(1) + _shock(rng, MINUTE_STEP_VOL)))
        high = max(high, price)
        low = min(low, price)
        volume += Decimal(rng.randint(2_000, 20_000))
    return RawBar(
        ts_utc=minute_utc,
        open=prev_close,
        high=high,
        low=low,
        close=price,
        volume=volume,
    )


def session_minutes(day: date) -> list[datetime]:
    first = IST.localize(datetime.combine(day, SESSION_OPEN))
    return [first + timedelta(minutes=i) for i in range(MINUTES_PER_SESSION)]


def trading_days_ending(end: date, count: int) -> list[date]:
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if is_trading_day(cursor):
            days.append(cursor)
        cursor -= timedelta(days=1)
    return list(reversed(days))


def last_completed_session(now: datetime) -> date:
    """The latest trading day whose session has finished (after 15:30 IST) at `now`."""
    ist = to_ist(now)
    day = ist.date()
    if is_trading_day(day) and ist.time() >= SESSION_CLOSE:
        return day
    day -= timedelta(days=1)
    while not is_trading_day(day):
        day -= timedelta(days=1)
    return day


def first_synthetic_session(now: datetime) -> date:
    """First session of the 1d synthetic history at `now`. The SYNTHETIC lot series starts here
    (D60)."""
    return trading_days_ending(last_completed_session(now), HISTORY_DAYS)[0]


def _daily_bar(rng: random.Random, prev_close: Decimal, start: datetime) -> RawBar:
    close = _tick(prev_close * (Decimal(1) + _shock(rng, DAILY_VOL)))
    wick = abs(_shock(rng, DAILY_VOL)) / 2
    high = _tick(max(prev_close, close) * (Decimal(1) + wick))
    low = _tick(min(prev_close, close) * (Decimal(1) - wick))
    return RawBar(
        ts_utc=start,
        open=prev_close,
        high=high,
        low=low,
        close=close,
        volume=Decimal(rng.randint(500_000, 5_000_000)),
    )


def build_history(symbol: str, now: datetime) -> dict[str, list[RawBar]]:
    """All timeframes of synthetic history for `symbol`, ending at the last completed session before
    `now`."""
    days = trading_days_ending(last_completed_session(now), HISTORY_DAYS)
    minute_window = set(days[-MINUTE_DAYS:])

    daily_rng = random.Random(f"{symbol}|1d")
    prev_close = seed_price(symbol)
    minutes: list[RawBar] = []
    daily: list[RawBar] = []

    for day in days:
        if day in minute_window:
            day_minutes: list[RawBar] = []
            for ts in session_minutes(day):
                bar = minute_path(symbol, ts, prev_close, STEPS_PER_MINUTE)
                day_minutes.append(bar)
                prev_close = bar.close
            minutes.extend(day_minutes)
            daily.append(aggregate(day_minutes, "1d")[0])
        else:
            bar = _daily_bar(daily_rng, prev_close, day_start_utc(day))
            daily.append(bar)
            prev_close = bar.close

    result: dict[str, list[RawBar]] = {"1d": daily, "1m": minutes}
    for timeframe in INTERVAL_SECONDS:
        if timeframe not in result:
            result[timeframe] = aggregate(minutes, timeframe)
    return result


class SyntheticAdapter(DataAdapter):
    """DataAdapter over the deterministic synthetic series. Builds each symbol's history once per
    instance."""

    name = SOURCE_NAME

    def __init__(self, now: datetime | None = None) -> None:
        self._now = now
        self._cache: dict[str, dict[str, list[RawBar]]] = {}

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        # Aliases share one walk: "NIFTY 50" and "NIFTY" resolve to the same underlying key.
        key = resolve_underlying(symbol) or symbol
        if key not in self._cache:
            self._cache[key] = build_history(key, self._now or now_utc())
        return FetchResult(bars=list(self._cache[key][timeframe]))
