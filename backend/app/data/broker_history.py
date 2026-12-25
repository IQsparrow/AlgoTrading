"""Flattrade history bars for `/candles/history` (D120): fetch only the missing range, store closed
bars once, one data source per series.

A series is (instrument, stored timeframe). Every broker load is recorded as an IngestionJob with
source `flattrade`; the SUCCEEDED Flattrade jobs of a series give the range the broker has already
been asked about, so a covered range is never asked again. A series that holds bars of another
source (for example `synthetic`) is never written to: the owner removes those bars first with
`delete_synthetic_series`.

The parsing helpers at the top are pure (no DB, no I/O).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, ValidationError
from app.core.time import as_utc, to_ist
from app.data.aggregate import day_start_utc
from app.data.synthetic import SOURCE_NAME as SYNTHETIC_SOURCE
from app.data.timeframes import INTERVAL_SECONDS
from app.data.types import RawBar
from app.db.models import Candle, IngestionJob, Instrument
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE, mixing_refusal
from app.fx.data import SYNTHETIC_SOURCE as FX_SYNTHETIC_SOURCE
from app.live.clock import flattrade_to_utc
from app.live.errors import BrokerRequestFailed, TokenExpired, TokenMissing

BROKER_SOURCE = "flattrade"
NOT_CONNECTED = "Not connected to Flattrade. Log in on Settings > Connections."
SYNTHETIC_SOURCES = frozenset({SYNTHETIC_SOURCE, FX_SYNTHETIC_SOURCE})
REAL_INSTRUMENT_SOURCES = frozenset({SCRIP_MASTER_SOURCE, REAL_LIVE_SOURCE})

# API timeframe -> (stored timeframe, Flattrade TPSeries interval). Daily uses EODChartData.
HISTORY_TIMEFRAMES: dict[str, tuple[str, str | None]] = {
    "1m": ("1m", "1"),
    "5m": ("5m", "5"),
    "15m": ("15m", "15"),
    "1h": ("60m", "60"),
    "1d": ("1d", None),
}
DAILY_TEXT_FORMATS = ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y")
_NO_DATA = re.compile(r"no data", re.IGNORECASE)
_ONE_SECOND = timedelta(seconds=1)
# A broker load also asks for this much before `from`, so a night, a weekend or a holiday with no
# bars is not read as the start of the broker's history (paging stops after a stretch this long
# with no bars).
OLDER_LOOKBACK = {"intraday": timedelta(days=5), "1d": timedelta(days=15)}


def _lookback(stored: str) -> timedelta:
    return OLDER_LOOKBACK["1d" if stored == "1d" else "intraday"]


def stored_timeframe(timeframe: str) -> str:
    """The stored timeframe of an API history timeframe ("1h" is stored as "60m")."""
    if timeframe not in HISTORY_TIMEFRAMES:
        raise ValidationError(
            "unsupported history timeframe",
            details={"timeframe": timeframe, "supported": sorted(HISTORY_TIMEFRAMES)},
        )
    return HISTORY_TIMEFRAMES[timeframe][0]


# --- pure parsing ------------------------------------------------------------------------------


def _rows(payload: Any) -> list[dict[str, Any]]:
    """TPSeries answers a list of objects; EODChartData a list of JSON strings. Anything else
    (a non-list, an unreadable string, a non-object) gives no rows."""
    if not isinstance(payload, list):
        return []
    rows: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise TypeError("not a number")
    number = Decimal(str(value).strip())
    if not number.is_finite():
        raise ValueError("not a finite number")
    return number


def _epoch(value: Any) -> datetime:
    return flattrade_to_utc(_decimal(value))


def _intraday_time(raw: dict[str, Any]) -> datetime:
    stamp = raw.get("time")
    if isinstance(stamp, (str, int, float, Decimal)) and not isinstance(stamp, bool):
        try:
            return flattrade_to_utc(stamp)
        except ValueError:
            pass
    return _epoch(raw.get("ssboe"))


def _daily_time(raw: dict[str, Any]) -> datetime:
    """IST midnight of the bar's trading day (the 1d bar convention, app.data.aggregate)."""
    stamp = raw.get("time")
    if isinstance(stamp, str):
        text = stamp.strip()
        for fmt in DAILY_TEXT_FORMATS:
            try:
                return day_start_utc(datetime.strptime(text, fmt).date())
            except ValueError:
                continue
        try:
            return day_start_utc(_ist_date(flattrade_to_utc(text)))
        except ValueError:
            pass
    return day_start_utc(_ist_date(_epoch(raw.get("ssboe"))))


def _ist_date(ts: datetime) -> date:
    return to_ist(ts).date()


def parse_history(
    payload: Any, timeframe: str, start: datetime, end: datetime, now: datetime
) -> list[RawBar]:
    """Closed bars of `timeframe` (stored form) with open time in [start, end], oldest first.

    The forming bar (open + interval > now) is dropped. Rows with a missing or unreadable time or
    price, or inconsistent prices (high below open/close/low), are skipped. Prices and volume are
    Decimal; open_interest is None when the row has none. Volume is the interval volume `intv`,
    else `v`.
    """
    step = timedelta(seconds=INTERVAL_SECONDS[timeframe])
    bars: dict[datetime, RawBar] = {}
    for raw in _rows(payload):
        try:
            ts = _daily_time(raw) if timeframe == "1d" else _intraday_time(raw)
            open_, high, low, close = (_decimal(raw[k]) for k in ("into", "inth", "intl", "intc"))
            volume_raw = raw.get("intv")
            if volume_raw in (None, ""):
                volume_raw = raw.get("v")
            volume = Decimal(0) if volume_raw in (None, "") else _decimal(volume_raw)
            oi_raw = raw.get("oi")
            open_interest = None if oi_raw in (None, "") else _decimal(oi_raw)
        except (KeyError, TypeError, ValueError, ArithmeticError, InvalidOperation):
            continue
        if high < max(open_, close, low) or low > min(open_, close):
            continue
        if ts + step > now or not start <= ts <= end:
            continue
        bars[ts] = RawBar(
            ts_utc=ts,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=volume,
            open_interest=open_interest,
        )
    return [bars[ts] for ts in sorted(bars)]


def merge_spans(spans: Iterable[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """Overlapping or touching [from, to] spans merged, oldest first."""
    merged: list[tuple[datetime, datetime]] = []
    for lo, hi in sorted(spans):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def missing_ranges(
    covered: list[tuple[datetime, datetime]], start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    """Parts of [start, end] outside the covered spans (merged, oldest first). Each part shares
    its ends with the neighbouring covered spans, so a load closes the gap it fills."""
    if start >= end:
        return []
    parts: list[tuple[datetime, datetime]] = []
    cursor = start
    for lo, hi in covered:
        if hi < cursor:
            continue
        if lo > end:
            break
        if lo > cursor:
            parts.append((cursor, lo))
        cursor = max(cursor, hi)
        if cursor >= end:
            return parts
    if cursor < end:
        parts.append((cursor, end))
    return parts


# --- broker access -----------------------------------------------------------------------------


@dataclass(frozen=True)
class BrokerAccess:
    """The read-only parts of the live Flattrade stack history needs."""

    call: Callable[[str, dict[str, Any]], Any]
    exchange_of: Callable[[Instrument], str]
    logged_in: Callable[[], bool]


def current_broker() -> BrokerAccess | None:
    """The live Flattrade stack, or None when there is none (other live broker, no stack)."""
    try:
        from app.live.runtime import live_stack

        stack = live_stack()
    except AppError:
        return None
    if stack.broker_id != BROKER_SOURCE or stack.client is None:
        return None
    sessions = stack.sessions
    return BrokerAccess(
        call=stack.client.call,
        exchange_of=stack.exchange_of,
        logged_in=lambda: sessions.current() is not None,
    )


def _fetch(
    broker: BrokerAccess,
    instrument: Instrument,
    timeframe: str,
    start: datetime,
    end: datetime,
    now: datetime,
) -> list[RawBar]:
    stored, interval = HISTORY_TIMEFRAMES[timeframe]
    exchange = broker.exchange_of(instrument)
    st, et = str(int(start.timestamp())), str(int(end.timestamp()))
    if interval is None:
        values: dict[str, Any] = {"sym": f"{exchange}:{instrument.symbol}", "from": st, "to": et}
        endpoint = "EODChartData"
    else:
        values = {
            "exch": exchange,
            "token": instrument.instrument_token,
            "st": st,
            "et": et,
            "intrv": interval,
            "ordersource": "API",
        }
        endpoint = "TPSeries"
    try:
        payload = broker.call(endpoint, values)
    except BrokerRequestFailed as exc:
        if _NO_DATA.search(exc.message):  # Noren answers Not_Ok "no data" for an empty range
            return []
        raise
    return parse_history(payload, stored, start, end, now)


# --- series bookkeeping ------------------------------------------------------------------------


def series_sources(db: Session, instrument_id: str, timeframe: str) -> set[str]:
    """Sources whose SUCCEEDED loads wrote bars to this series (stored timeframe)."""
    return set(
        db.scalars(
            select(IngestionJob.source).where(
                IngestionJob.instrument_id == instrument_id,
                IngestionJob.timeframe == timeframe,
                IngestionJob.status == "SUCCEEDED",
                IngestionJob.rows_ingested > 0,
            )
        )
    )


def bar_source(db: Session, instrument_ids: Iterable[str], timeframe: str, fallback: str) -> str:
    """Where the stored bars of these series came from, for labelling a result. A generated source
    ("synthetic", "fx_synthetic") wins over any other, whatever the instrument is tagged: a sample
    series keeps its bars after the contract files tag the instrument as real. `fallback` when no
    load recorded a source."""
    sources: set[str] = set()
    for instrument_id in instrument_ids:
        sources |= series_sources(db, instrument_id, timeframe)
    generated = sources & SYNTHETIC_SOURCES
    if generated:
        return sorted(generated)[0]
    return sorted(sources)[0] if sources else fallback


def _covered(db: Session, instrument_id: str, timeframe: str) -> list[tuple[datetime, datetime]]:
    """Spans of this series the broker has already answered for, merged."""
    rows = db.execute(
        select(IngestionJob.from_ts, IngestionJob.to_ts).where(
            IngestionJob.instrument_id == instrument_id,
            IngestionJob.timeframe == timeframe,
            IngestionJob.source == BROKER_SOURCE,
            IngestionJob.status == "SUCCEEDED",
        )
    ).all()
    return merge_spans((as_utc(lo), as_utc(hi)) for lo, hi in rows)


def _has_bars(db: Session, instrument_id: str, timeframe: str, before: datetime | None) -> bool:
    stmt = select(Candle.id).where(
        Candle.instrument_id == instrument_id, Candle.timeframe == timeframe
    )
    if before is not None:
        stmt = stmt.where(Candle.ts_utc < before)
    return db.scalar(stmt.limit(1)) is not None


def _write_refusal(db: Session, instrument: Instrument, timeframe: str, api_tf: str) -> str | None:
    if instrument.data_source in SYNTHETIC_SOURCES:
        return f"{instrument.symbol} is synthetic; Flattrade bars are not written to it"
    refusal = mixing_refusal(instrument, BROKER_SOURCE)
    if refusal:
        return refusal
    foreign = sorted(series_sources(db, instrument.id, timeframe) - {BROKER_SOURCE})
    if foreign and _has_bars(db, instrument.id, timeframe, None):
        return (
            f"{instrument.symbol} {api_tf} holds {', '.join(foreign)} bars; Flattrade bars are not "
            "mixed in. The owner can remove them first (DELETE /candles/synthetic)."
        )
    return None


def _insert_new(db: Session, instrument_id: str, timeframe: str, bars: list[RawBar]) -> int:
    if not bars:
        return 0
    existing = {
        as_utc(ts)
        for ts in db.scalars(
            select(Candle.ts_utc).where(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == timeframe,
                Candle.ts_utc >= bars[0].ts_utc,
                Candle.ts_utc <= bars[-1].ts_utc,
            )
        )
    }
    new = [b for b in bars if b.ts_utc not in existing]
    db.add_all(
        Candle(
            instrument_id=instrument_id,
            timeframe=timeframe,
            ts_utc=b.ts_utc,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
            open_interest=b.open_interest,
            quality_flags="",
        )
        for b in new
    )
    db.flush()
    return len(new)


def _job(
    db: Session,
    instrument_id: str,
    timeframe: str,
    start: datetime,
    end: datetime,
    *,
    rows: int = 0,
    error: str | None = None,
) -> None:
    db.add(
        IngestionJob(
            source=BROKER_SOURCE,
            instrument_id=instrument_id,
            timeframe=timeframe,
            from_ts=start,
            to_ts=end,
            status="FAILED" if error else "SUCCEEDED",
            rows_ingested=rows,
            error=None if error is None else error[:500],
        )
    )


# --- the history read --------------------------------------------------------------------------


@dataclass
class HistoryPage:
    bars: list[Candle]
    next_from: datetime | None
    next_to: datetime | None
    source: str | None
    connected: bool
    message: str | None


def load_history(
    db: Session,
    instrument: Instrument,
    timeframe: str,
    start: datetime | None,
    end: datetime,
    limit: int,
    broker: BrokerAccess | None,
    now: datetime,
) -> HistoryPage:
    """Stored bars of the series in [start, end], after asking Flattrade for the missing part.

    The broker is asked only when `start` is given, a session is logged in and the instrument has a
    broker token, and only for the part of [start - OLDER_LOOKBACK, end] no earlier Flattrade load
    covered (bars still forming are never asked for or stored). A series
    holding bars of another source is refused (ValidationError) before any broker call. No session
    (or a session that expired during the call) is not an error: the stored bars come back with
    `connected` False and a message.

    Paging toward older bars: the page holds the newest `limit` bars of [start, end], oldest
    first. `next_from`/`next_to` is the next older range to ask for (pass them as `from`/`to`):
    - more bars than `limit` in the range: the rest of the same range (`next_to` just before the
      oldest returned bar);
    - otherwise a window just before `start` (or before the oldest bar when `start` is not given)
      as long as the larger of: this range, `limit` bars, OLDER_LOOKBACK.
    `next_from` (and `next_to`) is None when there is nothing older: no stored bar before the
    boundary and either no broker to ask (not connected, no broker token), or Flattrade loads
    already covered OLDER_LOOKBACK before the boundary and returned no bars there (the broker has
    no older bars; the stored start is reached). Each page moves the boundary back and each load
    covers OLDER_LOOKBACK before `from`, so paging ends at most that far past the oldest bar.
    """
    stored = stored_timeframe(timeframe)
    step = timedelta(seconds=INTERVAL_SECONDS[stored])
    connected = broker is not None and broker.logged_in()
    message: str | None = None if connected else NOT_CONNECTED

    can_fetch = broker is not None and bool(instrument.instrument_token)
    if start is not None and connected and can_fetch and broker is not None:
        closed_end = min(end, now - step)  # the newest bar that can be closed opens by here
        covered = _covered(db, instrument.id, stored)
        ranges = missing_ranges(covered, start - _lookback(stored), closed_end)
        if ranges:
            refusal = _write_refusal(db, instrument, stored, timeframe)
            if refusal:
                raise ValidationError(
                    refusal, details={"instrument_id": instrument.id, "timeframe": timeframe}
                )
        for lo, hi in ranges:
            try:
                bars = _fetch(broker, instrument, timeframe, lo, hi, now)
            except (TokenMissing, TokenExpired):
                connected, message = False, NOT_CONNECTED
                break
            except BrokerRequestFailed as exc:
                _job(db, instrument.id, stored, lo, hi, error=exc.message)
                message = exc.message
                break
            inserted = _insert_new(db, instrument.id, stored, bars)
            _job(db, instrument.id, stored, lo, hi, rows=inserted)
        db.commit()

    stmt = select(Candle).where(
        Candle.instrument_id == instrument.id,
        Candle.timeframe == stored,
        Candle.ts_utc <= end,
    )
    if start is not None:
        stmt = stmt.where(Candle.ts_utc >= start)
    newest = list(db.scalars(stmt.order_by(Candle.ts_utc.desc()).limit(limit + 1)))
    truncated = len(newest) > limit
    bars_out = list(reversed(newest[:limit]))

    next_from: datetime | None = None
    next_to: datetime | None = None
    oldest = as_utc(bars_out[0].ts_utc) if bars_out else None
    if truncated and oldest is not None:
        next_to = oldest - _ONE_SECOND
        next_from = start if start is not None else oldest - max(end - oldest, step * limit)
    else:
        boundary = start if start is not None else oldest
        if boundary is not None:
            # Never a short window, so an empty night, weekend or holiday is crossed in few pages.
            span = max(end - boundary, step * limit, _lookback(stored))
            # The broker already answered for a full look-back before the boundary.
            reach = boundary - _lookback(stored)
            asked_before = any(
                lo <= reach and boundary <= hi for lo, hi in _covered(db, instrument.id, stored)
            )
            if _has_bars(db, instrument.id, stored, boundary):
                more = True
            elif not (connected and can_fetch):
                more = False
            else:
                more = not asked_before
            if more:
                next_from, next_to = boundary - span, boundary - _ONE_SECOND

    sources = series_sources(db, instrument.id, stored)
    foreign = sorted(sources - {BROKER_SOURCE})
    source = foreign[0] if foreign else (BROKER_SOURCE if sources else None)
    return HistoryPage(
        bars=bars_out,
        next_from=next_from,
        next_to=next_to,
        source=source,
        connected=connected,
        message=message,
    )


# --- removing synthetic bars from a real instrument --------------------------------------------


@dataclass
class SyntheticRemoval:
    timeframes: list[str]
    candles_deleted: int
    jobs_deleted: int


def delete_synthetic_series(
    db: Session, instrument: Instrument, timeframe: str | None
) -> SyntheticRemoval:
    """Delete the synthetic bars and their ingestion jobs from a real instrument's series.

    `timeframe` is an API history timeframe ("1h") or a stored one ("60m"); None means every
    timeframe. Refused for an instrument that is not real (scrip_master or the live index), and for
    a series that also holds bars of a non-synthetic source, because candles carry no source and
    the synthetic ones could not be told apart.
    """
    if instrument.data_source not in REAL_INSTRUMENT_SOURCES:
        raise ValidationError(
            f"{instrument.symbol} is not a real instrument; its synthetic bars are its data",
            details={"instrument_id": instrument.id, "data_source": instrument.data_source},
        )
    if timeframe is None:
        timeframes: Iterable[str] = sorted(INTERVAL_SECONDS)
    elif timeframe in HISTORY_TIMEFRAMES:
        timeframes = [HISTORY_TIMEFRAMES[timeframe][0]]
    elif timeframe in INTERVAL_SECONDS:
        timeframes = [timeframe]
    else:
        raise ValidationError(
            "unsupported timeframe",
            details={"timeframe": timeframe, "supported": sorted(INTERVAL_SECONDS)},
        )
    cleared: list[str] = []
    candles = jobs = 0
    for tf in timeframes:
        sources = series_sources(db, instrument.id, tf)
        synthetic = sources & SYNTHETIC_SOURCES
        if not synthetic:
            continue
        others = sources - SYNTHETIC_SOURCES
        if others:
            raise ValidationError(
                f"{instrument.symbol} {tf} also holds {', '.join(sorted(others))} bars; "
                "the synthetic ones cannot be told apart",
                details={"instrument_id": instrument.id, "timeframe": tf},
            )
        candles += _deleted(
            db.execute(
                delete(Candle).where(Candle.instrument_id == instrument.id, Candle.timeframe == tf)
            )
        )
        jobs += _deleted(
            db.execute(
                delete(IngestionJob).where(
                    IngestionJob.instrument_id == instrument.id,
                    IngestionJob.timeframe == tf,
                    IngestionJob.source.in_(SYNTHETIC_SOURCES),
                )
            )
        )
        cleared.append(tf)
    db.commit()
    return SyntheticRemoval(timeframes=cleared, candles_deleted=candles, jobs_deleted=jobs)


def _deleted(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)
