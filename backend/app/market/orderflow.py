"""Order flow from recorded ticks (C-5, D134; spec docs/16 section 10).

Everything here is read from `market_ticks`. Buy and sell volume are estimates (see
`app.live.tick_recorder.classify`); the totals are what the feed reported.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import IST, as_utc
from app.data.chart_timeframes import intraday_bucket_start
from app.db.models import Instrument, MarketTick, TickRecording

BUCKETS = (1, 3, 5, 15, 30, 60)  # minutes
MAX_PRICE_ROWS = 40  # rows of the session profile; a bar's footprint uses the same row size
ROW_STEPS = (1, 2, 5)
TAPE_ROWS = 60
RECENT_DATES = 10


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """The UTC start and end of one IST calendar day."""
    start = IST.localize(datetime.combine(day, time(0, 0)))
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def row_size(low: Decimal, high: Decimal, tick: Decimal) -> Decimal:
    """The smallest price step of 1, 2 or 5 (times ten) ticks that keeps the range in
    MAX_PRICE_ROWS rows."""
    tick = tick if tick > 0 else Decimal("0.05")
    scale = 1
    while True:
        for step in ROW_STEPS:
            size = tick * step * scale
            if (high - low) / size < MAX_PRICE_ROWS:
                return size
        scale *= 10


def _row(price: Decimal, size: Decimal) -> Decimal:
    return (price // size) * size


def _text(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _levels(book: dict[Decimal, list[int]]) -> list[dict[str, Any]]:
    """Price rows, highest first, each with its buy and sell volume."""
    return [
        {"price": _text(price), "buy": buy, "sell": sell}
        for price, (buy, sell) in sorted(book.items(), reverse=True)
    ]


def tick_dates(db: Session, instrument_id: str) -> list[str]:
    """The most recent IST days that hold ticks for this instrument, newest first."""
    latest = db.scalar(
        select(func.max(MarketTick.ts_utc)).where(MarketTick.instrument_id == instrument_id)
    )
    if latest is None:
        return []
    days: list[str] = []
    day = as_utc(latest).astimezone(IST).date()
    for _ in range(60):  # look back two months at most
        start, end = day_bounds(day)
        found = db.scalar(
            select(MarketTick.id)
            .where(
                MarketTick.instrument_id == instrument_id,
                MarketTick.ts_utc >= start,
                MarketTick.ts_utc < end,
            )
            .limit(1)
        )
        if found is not None:
            days.append(day.isoformat())
            if len(days) == RECENT_DATES:
                break
        day -= timedelta(days=1)
    return days


def order_flow(
    db: Session, instrument: Instrument, *, day: date | None = None, bucket: int = 5
) -> dict[str, Any]:
    """Delta bars, footprint, session profile and the tape of one day."""
    if bucket not in BUCKETS:
        allowed = ", ".join(str(b) for b in BUCKETS)
        raise ValidationError(f"bucket must be one of {allowed} minutes")
    dates = tick_dates(db, instrument.id)
    recording = (
        db.scalar(select(TickRecording.id).where(TickRecording.instrument_id == instrument.id))
        is not None
    )
    chosen = day.isoformat() if day is not None else (dates[0] if dates else None)
    out: dict[str, Any] = {
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "recording": recording,
        "dates": dates,
        "date": chosen,
        "bucket": bucket,
        "row_size": None,
        "summary": None,
        "bars": [],
        "profile": [],
        "tape": [],
    }
    if chosen is None:
        return out
    start, end = day_bounds(date.fromisoformat(chosen))
    ticks = db.execute(
        select(MarketTick.ts_utc, MarketTick.price, MarketTick.qty, MarketTick.side)
        .where(
            MarketTick.instrument_id == instrument.id,
            MarketTick.ts_utc >= start,
            MarketTick.ts_utc < end,
        )
        .order_by(MarketTick.ts_utc, MarketTick.id)
    ).all()
    if not ticks:
        return out
    low = min(t.price for t in ticks)
    high = max(t.price for t in ticks)
    size = row_size(low, high, instrument.tick_size)
    bars: list[dict[str, Any]] = []
    books: list[dict[Decimal, list[int]]] = []
    session: dict[Decimal, list[int]] = defaultdict(lambda: [0, 0])
    totals = {"B": 0, "S": 0, "N": 0}
    running = 0
    current: datetime | None = None
    for raw_ts, price, qty, side in ticks:
        opened = intraday_bucket_start(as_utc(raw_ts), bucket)
        if opened != current:
            current = opened
            bars.append(
                {
                    "time": opened.isoformat(),
                    "open": price,
                    "high": price,
                    "low": price,
                    "close": price,
                    "buy": 0,
                    "sell": 0,
                    "volume": 0,
                }
            )
            books.append(defaultdict(lambda: [0, 0]))
        bar = bars[-1]
        bar["high"] = max(bar["high"], price)
        bar["low"] = min(bar["low"], price)
        bar["close"] = price
        bar["volume"] += qty
        totals[side if side in totals else "N"] += qty
        if side in ("B", "S"):
            index = 0 if side == "B" else 1
            bar["buy" if side == "B" else "sell"] += qty
            level = _row(price, size)
            books[-1][level][index] += qty
            session[level][index] += qty
    for bar, book in zip(bars, books, strict=True):
        bar["delta"] = bar["buy"] - bar["sell"]
        running += bar["delta"]
        bar["cum_delta"] = running
        for name in ("open", "high", "low", "close"):
            bar[name] = _text(bar[name])
        bar["levels"] = _levels(book)
        busiest = max(book.items(), key=lambda item: item[1][0] + item[1][1], default=None)
        bar["poc"] = None if busiest is None else _text(busiest[0])
    out["row_size"] = _text(size)
    out["summary"] = {
        "ticks": len(ticks),
        "volume": totals["B"] + totals["S"] + totals["N"],
        "buy": totals["B"],
        "sell": totals["S"],
        "unknown": totals["N"],
        "delta": totals["B"] - totals["S"],
        "first": as_utc(ticks[0].ts_utc).isoformat(),
        "last": as_utc(ticks[-1].ts_utc).isoformat(),
    }
    out["bars"] = bars
    out["profile"] = _levels(session)
    out["tape"] = [
        {"time": as_utc(ts).isoformat(), "price": _text(price), "qty": qty, "side": side}
        for ts, price, qty, side in reversed(ticks[-TAPE_ROWS:])
    ]
    return out
