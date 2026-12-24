"""Price history from the broker into the Forex candle store (docs/29 section 10, docs/17).

MT5 bars are BID prices. A stored bar holds the mid price in open/high/low/close, computed as
bid + spread * point / 2 with the bar's own spread, and the spread itself in price units. The
source is `fx_mt5`; one instrument row per connection and symbol keeps two connections apart.
A bar that is still forming is never stored. Loading a range again adds only missing bars and
never changes a stored one.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ValidationError
from app.core.time import as_utc
from app.db.models import Candle, Instrument, Mt5Connection, Mt5HistoryRequest, Mt5Symbol
from app.fx.broker import mode_refusal
from app.mt5 import MT5_EXCHANGE, MT5_SOURCE, clean

# bridge name -> (candle store timeframe, seconds)
TIMEFRAMES: dict[str, tuple[str, int]] = {
    "M1": ("1m", 60),
    "M5": ("5m", 300),
    "M15": ("15m", 900),
    "M30": ("30m", 1800),
    "H1": ("60m", 3600),
    "H4": ("240m", 14400),
    "D1": ("1d", 86400),
}
CHUNK_MAX = 1000
MAX_BARS = 200_000
EXPIRES_AFTER = timedelta(minutes=5)
ACTIVE = ("queued", "running")
SIX_PLACES = Decimal("0.000001")


class HistoryBusy(AppError):
    code = "MT5_HISTORY_BUSY"
    http_status = 409


def expire_stuck(db: Session, row: Mt5Connection, now: datetime) -> None:
    """A request not finished within 5 minutes of being made becomes expired."""
    stuck = db.scalars(
        select(Mt5HistoryRequest).where(
            Mt5HistoryRequest.connection_id == row.id,
            Mt5HistoryRequest.status.in_(ACTIVE),
            Mt5HistoryRequest.created_at <= now - EXPIRES_AFTER,
        )
    ).all()
    for request in stuck:
        request.status = "expired"
        request.error = "not finished within 5 minutes"
        request.updated_at = now
    if stuck:
        db.commit()


def to_public(r: Mt5HistoryRequest) -> dict[str, Any]:
    return {
        "id": r.id,
        "symbol": r.symbol,
        "timeframe": r.timeframe,
        "from": as_utc(r.from_ts).isoformat(),
        "to": as_utc(r.to_ts).isoformat(),
        "status": r.status,
        "chunks_received": r.chunks_received,
        "bars_received": r.bars_received,
        "bars_stored": r.bars_stored,
        "error": r.error,
        "created_at": as_utc(r.created_at).isoformat(),
        "updated_at": as_utc(r.updated_at).isoformat(),
    }


def create_request(
    db: Session,
    row: Mt5Connection,
    *,
    symbol: str,
    timeframe: str,
    start: datetime,
    end: datetime,
    now: datetime,
) -> Mt5HistoryRequest:
    if timeframe not in TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
    start, end = as_utc(start), as_utc(end)
    if start >= end:
        raise ValidationError("from must be earlier than to")
    if (end - start).total_seconds() / TIMEFRAMES[timeframe][1] > MAX_BARS:
        raise ValidationError(f"a request covers at most {MAX_BARS} bars; ask for a shorter range")
    known = db.scalar(
        select(Mt5Symbol.id).where(
            Mt5Symbol.connection_id == row.id,
            Mt5Symbol.name == clean.symbol_name(symbol, "symbol"),
            Mt5Symbol.active.is_(True),
        )
    )
    if known is None:
        raise ValidationError("symbol does not exist or is not active on this connection")
    expire_stuck(db, row, now)
    if db.scalar(
        select(Mt5HistoryRequest.id).where(
            Mt5HistoryRequest.connection_id == row.id, Mt5HistoryRequest.status.in_(ACTIVE)
        )
    ):
        raise HistoryBusy("another history request is still running on this connection")
    request = Mt5HistoryRequest(
        connection_id=row.id,
        symbol=symbol,
        timeframe=timeframe,
        from_ts=start,
        to_ts=end,
        status="queued",
        created_at=now,
        updated_at=now,
    )
    db.add(request)
    db.commit()
    return request


def list_requests(db: Session, row: Mt5Connection, now: datetime, limit: int) -> list[Any]:
    expire_stuck(db, row, now)
    rows = db.scalars(
        select(Mt5HistoryRequest)
        .where(Mt5HistoryRequest.connection_id == row.id)
        .order_by(Mt5HistoryRequest.created_at.desc())
        .limit(limit)
    )
    return [to_public(r) for r in rows]


def hand_out(db: Session, row: Mt5Connection, now: datetime) -> list[dict[str, Any]]:
    """The request the reply gives the bridge, at most one. It becomes `running`."""
    expire_stuck(db, row, now)
    request = db.scalar(
        select(Mt5HistoryRequest)
        .where(Mt5HistoryRequest.connection_id == row.id, Mt5HistoryRequest.status.in_(ACTIVE))
        .order_by(Mt5HistoryRequest.created_at)
        .limit(1)
    )
    if request is None or request.status != "queued":
        return []
    request.status = "running"
    request.updated_at = now
    return [
        {
            "request_id": request.id,
            "symbol": request.symbol,
            "timeframe": request.timeframe,
            "from": int(as_utc(request.from_ts).timestamp()),
            "to": int(as_utc(request.to_ts).timestamp()),
        }
    ]


# ------------------------------------------------------------------ receiving bars


def _fail(db: Session, request: Mt5HistoryRequest, message: str, now: datetime) -> ValidationError:
    request.status = "failed"
    request.error = message[:200]
    request.updated_at = now
    db.commit()
    return ValidationError(message)


def receive_chunk(
    db: Session,
    row: Mt5Connection,
    *,
    request_id: str,
    chunk: int,
    done: bool,
    bars: list[Any],
    now: datetime,
) -> dict[str, Any]:
    expire_stuck(db, row, now)
    request = db.scalar(
        select(Mt5HistoryRequest).where(
            Mt5HistoryRequest.id == request_id, Mt5HistoryRequest.connection_id == row.id
        )
    )
    if request is None:
        raise ValidationError("unknown history request")
    if request.status != "running":
        raise ValidationError(f"the history request is {request.status}, not running")
    chunk = clean.whole(chunk, "chunk", 0, 1_000_000)
    if chunk < request.chunks_received:
        return {"stored": 0, "replayed": True}  # already taken; a repeat changes nothing
    if chunk > request.chunks_received:
        raise _fail(db, request, "history chunks must arrive in order, starting at chunk 0", now)
    try:
        accepted = _check_bars(request, bars, now)
    except ValidationError as exc:
        raise _fail(db, request, exc.message, now) from None
    if request.bars_received + len(accepted) > MAX_BARS:
        raise _fail(db, request, f"more than {MAX_BARS} bars", now)
    stored = _store(db, row, request, accepted)
    request.chunks_received += 1
    request.bars_received += len(accepted)
    request.bars_stored += stored
    request.updated_at = now
    if done:
        request.status = "done"
    db.commit()
    return {"stored": stored, "received": len(accepted), "status": request.status}


def _check_bars(request: Mt5HistoryRequest, raw: list[Any], now: datetime) -> list[clean.Bar]:
    """Every bar is checked before any is stored: a chunk is taken whole or not at all."""
    seconds = TIMEFRAMES[request.timeframe][1]
    first, last = int(as_utc(request.from_ts).timestamp()), int(as_utc(request.to_ts).timestamp())
    now_s = int(now.timestamp())
    seen: dict[int, clean.Bar] = {}
    for item in raw:
        bar = clean.clean_bar(item)
        if bar.time + seconds > now_s:
            raise ValidationError("a bar that is still forming cannot be stored")
        if not first <= bar.time <= last:
            raise ValidationError("a bar lies outside the requested range")
        seen.setdefault(bar.time, bar)
    return sorted(seen.values(), key=lambda b: b.time)


def mid_price(bid: Decimal, spread_points: int, point: Decimal) -> Decimal:
    """MT5 bars hold bid prices: mid = bid + spread * point / 2."""
    return (bid + Decimal(spread_points) * point / 2).quantize(SIX_PLACES, ROUND_HALF_UP)


def series_instrument(db: Session, row: Mt5Connection, symbol: Mt5Symbol) -> Instrument:
    """The instrument holding this connection's bars of this symbol, made on first use."""
    found = db.scalar(
        select(Instrument).where(
            Instrument.exchange == MT5_EXCHANGE,
            Instrument.instrument_token == row.id,
            Instrument.symbol == symbol.name,
        )
    )
    if found is not None:
        return found
    found = Instrument(
        symbol=symbol.name,
        exchange=MT5_EXCHANGE,
        segment=MT5_EXCHANGE,
        name=symbol.description[:120],
        lot_size=1,
        tick_size=max(symbol.point.quantize(SIX_PLACES), SIX_PLACES),
        instrument_token=row.id,
        data_source=MT5_SOURCE,
    )
    db.add(found)
    db.flush()
    return found


def _store(
    db: Session, row: Mt5Connection, request: Mt5HistoryRequest, bars: list[clean.Bar]
) -> int:
    return store_bars(db, row, request.symbol, request.timeframe, bars)


def store_bars(
    db: Session, row: Mt5Connection, symbol_name: str, timeframe_name: str, bars: list[clean.Bar]
) -> int:
    """Add the bars not stored yet and return how many were new. A stored bar is never changed,
    so loading a range twice, or a live bar that history already holds, adds nothing."""
    if not bars:
        return 0
    symbol = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == symbol_name)
    )
    if symbol is None:
        raise ValidationError("the symbol is no longer on this connection")
    instrument = series_instrument(db, row, symbol)
    timeframe = TIMEFRAMES[timeframe_name][0]
    low, high = (datetime.fromtimestamp(t, UTC) for t in (bars[0].time, bars[-1].time))
    held = {
        as_utc(ts)
        for ts in db.scalars(
            select(Candle.ts_utc).where(
                Candle.instrument_id == instrument.id,
                Candle.timeframe == timeframe,
                Candle.ts_utc >= low,
                Candle.ts_utc <= high,
            )
        )
    }
    fresh = [b for b in bars if datetime.fromtimestamp(b.time, UTC) not in held]
    point = symbol.point
    db.add_all(
        Candle(
            instrument_id=instrument.id,
            timeframe=timeframe,
            ts_utc=datetime.fromtimestamp(b.time, UTC),
            open=mid_price(b.open, b.spread, point),
            high=mid_price(b.high, b.spread, point),
            low=mid_price(b.low, b.spread, point),
            close=mid_price(b.close, b.spread, point),
            volume=Decimal(b.tick_volume),  # ticks in the bar, not traded units
            spread=(Decimal(b.spread) * point).quantize(SIX_PLACES, ROUND_HALF_UP),
            quality_flags="",
        )
        for b in fresh
    )
    db.flush()
    return len(fresh)


# ------------------------------------------------------------------ reading and clearing


def candle_rows(
    db: Session,
    row: Mt5Connection,
    *,
    symbol: Mt5Symbol,
    timeframe: str,
    start: datetime | None,
    end: datetime | None,
    limit: int,
) -> list[Candle]:
    """Stored bars of this series, ascending. With a start: the first `limit` bars from it.
    Without one: the latest `limit` bars up to `end`, so nothing after `end` is ever read."""
    if timeframe not in TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
    if start is not None and end is not None and as_utc(start) >= as_utc(end):
        raise ValidationError("from must be earlier than to")
    instrument = db.scalar(
        select(Instrument).where(
            Instrument.exchange == MT5_EXCHANGE,
            Instrument.instrument_token == row.id,
            Instrument.symbol == symbol.name,
        )
    )
    if instrument is None:
        return []
    stmt = select(Candle).where(
        Candle.instrument_id == instrument.id, Candle.timeframe == TIMEFRAMES[timeframe][0]
    )
    if end is not None:
        stmt = stmt.where(Candle.ts_utc <= as_utc(end))
    if start is not None:
        return list(
            db.scalars(
                stmt.where(Candle.ts_utc >= as_utc(start)).order_by(Candle.ts_utc).limit(limit)
            )
        )
    newest = db.scalars(stmt.order_by(Candle.ts_utc.desc()).limit(limit))
    return list(reversed(newest.all()))


def read_candles(
    db: Session,
    row: Mt5Connection,
    *,
    symbol: Mt5Symbol,
    timeframe: str,
    start: datetime | None,
    end: datetime | None,
    limit: int,
) -> dict[str, Any]:
    items = candle_rows(
        db, row, symbol=symbol, timeframe=timeframe, start=start, end=end, limit=limit
    )
    return {
        "symbol": symbol.name,
        "timeframe": timeframe,
        "source": MT5_SOURCE,
        "price": "mid",
        "items": [
            {
                "time": as_utc(c.ts_utc).isoformat(),
                "open": clean.show(c.open),
                "high": clean.show(c.high),
                "low": clean.show(c.low),
                "close": clean.show(c.close),
                "volume": clean.show(c.volume),
                "spread": None if c.spread is None else clean.show(c.spread),
            }
            for c in items
        ],
    }


def list_series(db: Session, row: Mt5Connection) -> list[dict[str, Any]]:
    """The symbols that have stored bars, with the timeframes held and the series instrument id a
    backtest names (docs/29 section 11.4). `refusal` says why a backtest of the symbol would be
    refused for its modes, or is null."""
    found = db.execute(
        select(
            Instrument.id,
            Instrument.symbol,
            Candle.timeframe,
            func.count(Candle.id),
            func.min(Candle.ts_utc),
            func.max(Candle.ts_utc),
        )
        .join(Candle, Candle.instrument_id == Instrument.id)
        .where(Instrument.exchange == MT5_EXCHANGE, Instrument.instrument_token == row.id)
        .group_by(Instrument.id, Instrument.symbol, Candle.timeframe)
        .order_by(Instrument.symbol)
    ).all()
    settings = {
        s.name: s for s in db.scalars(select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id))
    }
    names = {store: bridge for bridge, (store, _) in TIMEFRAMES.items()}
    out: dict[str, dict[str, Any]] = {}
    for instrument_id, symbol, timeframe, count, first, last in found:
        item = out.get(symbol)
        if item is None:
            sym = settings.get(symbol)
            item = out[symbol] = {
                "instrument_id": instrument_id,
                "symbol": symbol,
                "description": "" if sym is None else sym.description,
                "refusal": (
                    "the symbol is no longer on the connection's list"
                    if sym is None
                    else mode_refusal(sym.calc_mode, sym.swap_mode)
                ),
                "timeframes": [],
            }
        item["timeframes"].append(
            {
                "timeframe": names.get(timeframe, timeframe),
                "bars": int(count),
                "from": as_utc(first).isoformat(),
                "to": as_utc(last).isoformat(),
            }
        )
    return list(out.values())


def clear_series(db: Session, row: Mt5Connection) -> None:
    """Remove every bar this connection stored, and the instruments that held them."""
    ids = list(
        db.scalars(
            select(Instrument.id).where(
                Instrument.exchange == MT5_EXCHANGE, Instrument.instrument_token == row.id
            )
        )
    )
    if ids:
        db.execute(delete(Candle).where(Candle.instrument_id.in_(ids)))
        db.execute(delete(Instrument).where(Instrument.id.in_(ids)))
