"""Forex market data (docs/17 P2.1): a deterministic synthetic series and a CSV reader.

Stored bars hold the mid price in OHLC and the spread (ask minus bid, price units) beside it.
One pair has one source: synthetic bars and CSV bars are never mixed in a series.
"""

from __future__ import annotations

import csv
import random
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import IO, Any

from app.core.errors import NotFoundError, ValidationError
from app.core.time import now_utc
from app.data.adapters.base import DataAdapter
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import FetchResult, RawBar
from app.fx import FX_EXCHANGE
from app.fx import sessions as fx_sessions
from app.fx.pairs import DEFAULT_PAIRS, PairSpec
from app.mt5 import MT5_SOURCE

SYNTHETIC_SOURCE = "fx_synthetic"
CSV_SOURCE = "fx_csv"
FX_SOURCES = (SYNTHETIC_SOURCE, CSV_SOURCE)

HISTORY_DAYS = 250  # trading days of 1d history
MINUTE_DAYS = 5  # trading days (one week) with full 1m history
STEPS_PER_MINUTE = 6
MINUTE_STEP_VOL = Decimal("0.00004")
DAILY_VOL = Decimal("0.006")

# SYNTHETIC starting levels. Placeholders, not market prints.
SEED_LEVELS: dict[str, Decimal] = {
    "EURUSD": Decimal("1.0800"),
    "GBPUSD": Decimal("1.2700"),
    "USDJPY": Decimal("150.00"),
    "AUDUSD": Decimal("0.6600"),
    "USDCAD": Decimal("1.3600"),
    "USDCHF": Decimal("0.8800"),
    "USDINR": Decimal("84.00"),
}


def fx_refusal(instrument: Any, adapter_name: str) -> str | None:
    """Reason this adapter may not write to this instrument, or None when allowed."""
    if instrument.data_source == MT5_SOURCE and adapter_name != MT5_SOURCE:
        return (
            f"{instrument.symbol} holds broker (MT5) bars; only the MT5 bridge writes to it "
            "(sources are not mixed in one series)"
        )
    is_pair = instrument.exchange == FX_EXCHANGE
    if is_pair != (adapter_name in FX_SOURCES):
        if is_pair:
            return f"{instrument.symbol} is a Forex pair; use a Forex data source"
        return f"{instrument.symbol} is not a Forex pair; {adapter_name} cannot write to it"
    if is_pair and instrument.data_source and instrument.data_source != adapter_name:
        return (
            f"{instrument.symbol} already holds {instrument.data_source} bars; "
            "sources are not mixed in one series (clear the pair's bars first)"
        )
    return None


def spec_for(symbol: str) -> PairSpec:
    for spec in DEFAULT_PAIRS:
        if spec.symbol == symbol:
            return spec
    two_decimal = symbol[3:] in ("JPY", "INR")
    return PairSpec(
        symbol=symbol,
        name=symbol,
        pip_size=Decimal("0.01") if two_decimal else Decimal("0.0001"),
        quote_precision=3 if two_decimal else 5,
        typical_spread_pips=Decimal("2"),
    )


# ------------------------------------------------------------------ aggregation


def bucket_start(ts: datetime, timeframe: str) -> datetime:
    """Start (UTC) of the bar holding `ts`. Daily bars open at the 17:00 New York rollover;
    intraday bars align to the UTC clock."""
    if timeframe == "1d":
        return fx_sessions.day_open_utc(fx_sessions.trading_day(ts))
    seconds = INTERVAL_SECONDS[timeframe]
    epoch = int(ts.astimezone(UTC).timestamp())
    return datetime.fromtimestamp(epoch - epoch % seconds, tz=UTC)


def aggregate(bars: Iterable[RawBar], timeframe: str) -> list[RawBar]:
    """Combine 1m bars. The spread of a bar is the mean spread of its minutes."""
    groups: dict[datetime, list[RawBar]] = {}
    for bar in sorted(bars, key=lambda b: b.ts_utc):
        groups.setdefault(bucket_start(bar.ts_utc, timeframe), []).append(bar)
    out: list[RawBar] = []
    for start, members in sorted(groups.items()):
        spreads = [m.spread for m in members if m.spread is not None]
        out.append(
            RawBar(
                ts_utc=start,
                open=members[0].open,
                high=max(m.high for m in members),
                low=min(m.low for m in members),
                close=members[-1].close,
                volume=sum((m.volume for m in members), Decimal(0)),
                spread=_point(sum(spreads, Decimal(0)) / len(spreads)) if spreads else None,
            )
        )
    return out


def _point(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ synthetic


def _round(value: Decimal, spec: PairSpec) -> Decimal:
    tick = spec.pip_size / 10
    return max((value / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP) * tick, tick)


def _shock(rng: random.Random, vol: Decimal) -> Decimal:
    # The draw is a float; it becomes Decimal at once and is never used as money itself.
    return Decimal(repr(rng.gauss(0.0, float(vol))))


def seed_price(spec: PairSpec) -> Decimal:
    if spec.symbol in SEED_LEVELS:
        return SEED_LEVELS[spec.symbol]
    rng = random.Random(f"fx|{spec.symbol}|open")
    return _round(Decimal(rng.randint(60, 180)) / 100, spec)


def synthetic_spread(spec: PairSpec, minute_utc: datetime) -> Decimal:
    """Typical spread, tighter in the London/New York overlap and wider around the rollover."""
    active = fx_sessions.active_sessions(minute_utc)
    ny = minute_utc.astimezone(fx_sessions.NEW_YORK)
    factor = Decimal("1")
    if "london" in active and "new_york" in active:
        factor = Decimal("0.8")
    elif not active:
        factor = Decimal("1.6")
    if ny.hour == 16 and ny.minute >= 55 or ny.hour == 17 and ny.minute < 10:
        factor = Decimal("3")
    return _point(spec.typical_spread_pips * factor * spec.pip_size)


def minute_bar(spec: PairSpec, minute_utc: datetime, prev_close: Decimal) -> RawBar:
    """One minute of the seeded walk. The same inputs always give the same bar."""
    rng = random.Random(f"fx|{spec.symbol}|{minute_utc.isoformat()}")
    price = prev_close
    high = low = prev_close
    for _ in range(STEPS_PER_MINUTE):
        price = _round(price * (Decimal(1) + _shock(rng, MINUTE_STEP_VOL)), spec)
        high, low = max(high, price), min(low, price)
    return RawBar(
        ts_utc=minute_utc,
        open=prev_close,
        high=high,
        low=low,
        close=price,
        volume=Decimal(rng.randint(20, 400)),  # tick count, not traded units
        spread=synthetic_spread(spec, minute_utc),
    )


def _daily_bar(spec: PairSpec, rng: random.Random, prev_close: Decimal, day: date) -> RawBar:
    close = _round(prev_close * (Decimal(1) + _shock(rng, DAILY_VOL)), spec)
    wick = abs(_shock(rng, DAILY_VOL)) / 2
    return RawBar(
        ts_utc=fx_sessions.day_open_utc(day),
        open=prev_close,
        high=_round(max(prev_close, close) * (Decimal(1) + wick), spec),
        low=_round(min(prev_close, close) * (Decimal(1) - wick), spec),
        close=close,
        volume=Decimal(rng.randint(50_000, 400_000)),
        spread=_point(spec.typical_spread_pips * spec.pip_size),
    )


def last_completed_day(now: datetime) -> date:
    """The latest Forex trading day that has fully closed at `now`."""
    day = fx_sessions.trading_day(now) - timedelta(days=1)
    while not fx_sessions.is_trading_day(day):
        day -= timedelta(days=1)
    return day


def trading_days_ending(end: date, count: int) -> list[date]:
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if fx_sessions.is_trading_day(cursor):
            days.append(cursor)
        cursor -= timedelta(days=1)
    return list(reversed(days))


def day_minutes(day: date) -> list[datetime]:
    start = fx_sessions.day_open_utc(day)
    end = fx_sessions.day_open_utc(day + timedelta(days=1))
    count = int((end - start).total_seconds() // 60)
    return [start + timedelta(minutes=i) for i in range(count)]


def build_history(symbol: str, now: datetime) -> dict[str, list[RawBar]]:
    """Every timeframe of the synthetic series, ending at the last completed trading day."""
    spec = spec_for(symbol)
    days = trading_days_ending(last_completed_day(now), HISTORY_DAYS)
    minute_window = set(days[-MINUTE_DAYS:])
    daily_rng = random.Random(f"fx|{symbol}|1d")
    prev_close = seed_price(spec)
    minutes: list[RawBar] = []
    daily: list[RawBar] = []
    for day in days:
        if day in minute_window:
            todays: list[RawBar] = []
            for ts in day_minutes(day):
                bar = minute_bar(spec, ts, prev_close)
                todays.append(bar)
                prev_close = bar.close
            minutes.extend(todays)
            daily.append(aggregate(todays, "1d")[0])
        else:
            bar = _daily_bar(spec, daily_rng, prev_close, day)
            daily.append(bar)
            prev_close = bar.close
    result: dict[str, list[RawBar]] = {"1d": daily, "1m": minutes}
    for timeframe in INTERVAL_SECONDS:
        if timeframe not in result:
            result[timeframe] = aggregate(minutes, timeframe)
    return result


class FxSyntheticAdapter(DataAdapter):
    """Deterministic Forex series. These are NOT real prices."""

    name = SYNTHETIC_SOURCE

    def __init__(self, now: datetime | None = None) -> None:
        self._now = now
        self._cache: dict[str, dict[str, list[RawBar]]] = {}

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        if symbol not in self._cache:
            self._cache[symbol] = build_history(symbol, self._now or now_utc())
        return FetchResult(bars=list(self._cache[symbol][timeframe]))


# ------------------------------------------------------------------ CSV

_SAFE_SYMBOL = re.compile(r"^[A-Z]{6}$")
MID_COLUMNS = ("open", "high", "low", "close")
BID_COLUMNS = tuple(f"bid_{c}" for c in MID_COLUMNS)
ASK_COLUMNS = tuple(f"ask_{c}" for c in MID_COLUMNS)


class FxCSVAdapter(DataAdapter):
    """Reads {SYMBOL}_{timeframe}.csv from the Forex CSV folder.

    Header, one of:
    - `timestamp,open,high,low,close[,volume][,spread | spread_pips]`: mid prices. With no
      spread column the pair's typical spread is stored.
    - `timestamp,bid_open,bid_high,bid_low,bid_close,ask_open,ask_high,ask_low,ask_close[,volume]`:
      the mid is the average of bid and ask, the spread is ask close minus bid close.
    Timestamps are ISO-8601; a time with no offset is read as UTC.
    """

    name = CSV_SOURCE

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)

    def path_for(self, symbol: str, timeframe: str) -> Path:
        if not _SAFE_SYMBOL.match(symbol):
            raise ValidationError(f"unsafe symbol for CSV lookup: {symbol!r}")
        return self.base_dir / f"{symbol}_{timeframe}.csv"

    def fetch(self, *, symbol: str, exchange: str, timeframe: str) -> FetchResult:
        path = self.path_for(symbol, timeframe)
        if not path.is_file():
            raise NotFoundError(
                f"no Forex CSV for {symbol} {timeframe}", details={"file": path.name}
            )
        with path.open(newline="", encoding="utf-8") as fh:
            return parse_fx_csv(fh, spec_for(symbol))


def parse_fx_csv(fh: IO[str], spec: PairSpec) -> FetchResult:
    reader = csv.DictReader(fh)
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    if "timestamp" not in headers:
        raise ValidationError("CSV is missing required columns", details={"missing": ["timestamp"]})
    quoted = all(c in headers for c in BID_COLUMNS + ASK_COLUMNS)
    if not quoted:
        missing = [c for c in MID_COLUMNS if c not in headers]
        if missing:
            raise ValidationError(
                "CSV needs mid columns (open, high, low, close) or all bid_ and ask_ columns",
                details={"missing": missing},
            )
    typical = spec.typical_spread_pips * spec.pip_size
    bars: list[RawBar] = []
    rejected = 0
    for row in reader:
        try:
            bars.append(_quoted_bar(row) if quoted else _mid_bar(row, spec, typical))
        except (ValueError, InvalidOperation, TypeError, KeyError):
            rejected += 1
    return FetchResult(bars=bars, rejected_rows=rejected)


def _ts(raw: str) -> datetime:
    ts = datetime.fromisoformat(raw.strip())
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def _dec(raw: str | None) -> Decimal:
    value = Decimal((raw or "").strip())
    if not value.is_finite():
        raise ValueError("non-finite number")
    return _point(value)


def _volume(row: dict[str, Any]) -> Decimal:
    raw = (row.get("volume") or "").strip()
    return _dec(raw) if raw else Decimal(0)


def _mid_bar(row: dict[str, Any], spec: PairSpec, typical: Decimal) -> RawBar:
    spread = typical
    if (row.get("spread") or "").strip():
        spread = _dec(row["spread"])
    elif (row.get("spread_pips") or "").strip():
        spread = _point(_dec(row["spread_pips"]) * spec.pip_size)
    if spread < 0:
        raise ValueError("negative spread")
    return RawBar(
        ts_utc=_ts(row["timestamp"]),
        open=_dec(row["open"]),
        high=_dec(row["high"]),
        low=_dec(row["low"]),
        close=_dec(row["close"]),
        volume=_volume(row),
        spread=spread,
    )


def _quoted_bar(row: dict[str, Any]) -> RawBar:
    bid = {c: _dec(row[f"bid_{c}"]) for c in MID_COLUMNS}
    ask = {c: _dec(row[f"ask_{c}"]) for c in MID_COLUMNS}
    spread = ask["close"] - bid["close"]
    if spread < 0:
        raise ValueError("ask below bid")
    mid = {c: _point((bid[c] + ask[c]) / 2) for c in MID_COLUMNS}
    return RawBar(
        ts_utc=_ts(row["timestamp"]),
        open=mid["open"],
        high=mid["high"],
        low=mid["low"],
        close=mid["close"],
        volume=_volume(row),
        spread=_point(spread),
    )
