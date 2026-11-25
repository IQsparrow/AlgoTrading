"""Deterministic SYNTHETIC OHLCV generator for demos/tests. NOT real market data."""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from app.core.sessions import SESSION_CLOSE, SESSION_OPEN, is_trading_day
from app.core.time import IST
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import RawBar

TICK = Decimal("0.05")


def _at_ist(day: date, at: time) -> datetime:
    """Localize a wall-clock IST time. pytz zones must use localize(), not tzinfo=."""
    return IST.localize(datetime.combine(day, at))


def _tick(value: Decimal) -> Decimal:
    return (value / TICK).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * TICK


def _shock(rng: random.Random, scale: Decimal) -> Decimal:
    """Random relative move as Decimal; the float is only the RNG's raw draw."""
    return Decimal(str(rng.gauss(0, float(scale))))


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cursor = start
    while len(days) < count:
        if is_trading_day(cursor):
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def _session_starts(day: date, timeframe: str) -> list[datetime]:
    step = timedelta(seconds=INTERVAL_SECONDS[timeframe])
    cursor = _at_ist(day, SESSION_OPEN)
    end = _at_ist(day, SESSION_CLOSE)
    starts: list[datetime] = []
    while cursor < end:
        starts.append(cursor)
        cursor += step
    return starts


def synthetic_bars(symbol: str, timeframe: str, start: date, trading_days: int) -> list[RawBar]:
    """Random walk seeded by symbol, so the same inputs always yield the same bars."""
    rng = random.Random(symbol)
    vol = Decimal("0.01") if timeframe == "1d" else Decimal("0.002")
    close = Decimal(rng.randint(200, 3000))  # starting price
    bars: list[RawBar] = []

    for day in _trading_days(start, trading_days):
        if timeframe == "1d":
            stamps = [_at_ist(day, time.min)]
        else:
            stamps = _session_starts(day, timeframe)
        for ts in stamps:
            open_ = close
            close = _tick(open_ * (1 + _shock(rng, vol)))
            hi = _tick(max(open_, close) * (1 + abs(_shock(rng, vol / 2))))
            lo = _tick(min(open_, close) * (1 - abs(_shock(rng, vol / 2))))
            hi = max(hi, open_, close)
            lo = min(lo, open_, close)
            bars.append(
                RawBar(
                    ts_utc=ts.astimezone(timezone.utc),
                    open=open_,
                    high=hi,
                    low=lo,
                    close=close,
                    volume=Decimal(rng.randint(100_000, 2_000_000)),
                )
            )
    return bars


def write_csv(path: Path, bars: list[RawBar]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("timestamp,open,high,low,close,volume\n")
        for b in bars:
            ts_ist = b.ts_utc.astimezone(IST).isoformat()
            fh.write(f"{ts_ist},{b.open},{b.high},{b.low},{b.close},{b.volume}\n")
