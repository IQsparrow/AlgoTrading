"""Reads what the recorder stored. Every answer comes from proven data: what was not recorded, or
has lost trades, is marked or left out, never filled in.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pyarrow.dataset as ds
import pyarrow.parquet as pq
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import OfFile, OfHeatmapMinute, OfInstrument, OfMinute, OfRecording
from app.orderflow.collector import Collector
from app.orderflow.flow import MINUTE, Bar
from app.orderflow.footprint import FootBar, FootRow, imbalances, point_of_control
from app.orderflow.heatmap import Column
from app.orderflow.packing import unpack_levels, unpack_seconds, unpack_summary
from app.orderflow.profile import Minutes, Part, join
from app.orderflow.recorded import trade_print
from app.orderflow.types import InstrumentSpec, TradePrint

Value = Literal["average", "largest"]


def contract(db: Session, instrument_id: str) -> tuple[OfInstrument, InstrumentSpec] | None:
    """The newest form of a recorded contract. Data from before a change of its tick or step size
    is kept under the older form and not mixed in."""
    venue, _, symbol = instrument_id.partition(":")
    row = db.scalars(
        select(OfInstrument)
        .where(OfInstrument.venue == venue, OfInstrument.symbol == symbol)
        .order_by(OfInstrument.last_seen.desc())
        .limit(1)
    ).first()
    return None if row is None else (row, spec_of(row))


def spec_of(row: OfInstrument) -> InstrumentSpec:
    tick, step = row.tick_size.normalize(), row.step_size.normalize()
    return InstrumentSpec(
        venue=row.venue,
        symbol=row.symbol,
        instrument_type=row.instrument_type,
        base_asset=row.base_asset,
        quote_asset=row.quote_asset,
        tick_size=tick,
        step_size=step,
        price_precision=max(0, -int(tick.as_tuple().exponent)),
        qty_precision=max(0, -int(step.as_tuple().exponent)),
        contract_multiplier=row.contract_multiplier.normalize(),
        data_source=row.data_source,
        simulated=row.simulated,
    )


# --- footprint ------------------------------------------------------------------------------------


def minutes(db: Session, instrument: str, start_ms: int, end_ms: int) -> list[OfMinute]:
    """The minutes in the range and the nearest one on each side. Two recordings may share a
    minute: both parts are given, unless they hold the same trades; then the fuller one."""
    mine = select(OfMinute).where(OfMinute.instrument_id == instrument)
    # A minute can have several rows, so its neighbours are found by time first.
    times = select(func.max(OfMinute.start_ms)).where(
        OfMinute.instrument_id == instrument, OfMinute.start_ms < start_ms
    )
    later = select(func.min(OfMinute.start_ms)).where(
        OfMinute.instrument_id == instrument, OfMinute.start_ms >= end_ms
    )
    first = db.scalar(times)
    last = db.scalar(later)
    found = db.scalars(
        mine.where(
            OfMinute.start_ms >= (start_ms if first is None else first),
            OfMinute.start_ms < end_ms if last is None else OfMinute.start_ms <= last,
        ).order_by(OfMinute.start_ms, OfMinute.trades.desc())
    )
    kept: list[OfMinute] = []
    for row in found:
        if not any(
            k.start_ms == row.start_ms and k.first_id <= row.last_id and row.first_id <= k.last_id
            for k in reversed(kept[-8:])
        ):
            kept.append(row)
    kept.sort(key=lambda r: (r.start_ms, r.first_id))
    return kept


@dataclass
class StoredBar:
    foot: FootBar
    complete: bool  # the trade numbers run through it, and into it and out of it, without a break


def footprint(
    db: Session,
    instrument: str,
    start_ms: int,
    end_ms: int,
    interval_ms: int,
    size: int,
    ratio: int,
    least: int,
) -> Iterator[StoredBar]:
    """Bars from `start_ms` (cut to a whole bar) up to `end_ms`, oldest first. A bar without any
    trade is given only when the numbers around it prove that nothing traded."""
    start_ms -= start_ms % interval_ms
    end_ms += -end_ms % interval_ms
    parts = minutes(db, instrument, start_ms, end_ms)
    at = 0
    for start in range(start_ms, end_ms, interval_ms):
        end = start + interval_ms
        while at < len(parts) and parts[at].start_ms < start:
            at += 1
        until = at
        while until < len(parts) and parts[until].start_ms < end:
            until += 1
        chain = parts[max(0, at - 1) : until + 1]
        complete = (
            at > 0
            and until < len(parts)
            and all(a.last_id + 1 == b.first_id for a, b in zip(chain, chain[1:], strict=False))
            and all(m.trades == m.last_id - m.first_id + 1 for m in parts[at:until])
        )
        if at == until and not complete:
            continue
        yield StoredBar(_foot(start, parts[at:until], size, ratio, least), complete)


def bar_of(m: OfMinute) -> Bar:
    return Bar(
        m.start_ms, m.buy, m.sell, m.trades, m.open, m.high, m.low, m.close, m.first_id, m.last_id
    )


def _foot(start_ms: int, found: list[OfMinute], size: int, ratio: int, least: int) -> FootBar:
    bar = Bar(start_ms)
    rows: dict[int, tuple[int, int]] = {}
    for m in found:
        bar.merge(bar_of(m))
        for price, (buy, sell) in unpack_levels(m.levels).items():
            bought, sold = rows.get(price // size, (0, 0))
            rows[price // size] = (bought + buy, sold + sell)
    marks = imbalances(rows, ratio, least)
    listed = [FootRow(row, *rows[row], int(marks.get(row, 0))) for row in sorted(rows)]
    return FootBar(bar, listed, point_of_control(rows))


def parts(
    db: Session, instrument_id: str, spec: InstrumentSpec | None, start_ms: int, end_ms: int
) -> tuple[list[Part], InstrumentSpec | None]:
    """The stored minutes, unless they were stored with another tick or step size than `spec`."""
    found = contract(db, instrument_id)
    if found is None:
        return [], None
    row, stored = found
    if spec and (spec.tick_size, spec.step_size) != (stored.tick_size, stored.step_size):
        return [], None
    found_parts = [
        Part(bar_of(m), unpack_levels(m.levels)) for m in minutes(db, row.id, start_ms, end_ms)
    ]
    return found_parts, stored


async def minutes_of(
    source: Collector, start_ms: int, end_ms: int, db: Session | None, spec: InstrumentSpec
) -> Minutes:
    """What the running engine holds, and before that what was stored (`db`; none in a replay)."""
    memory, until = held(source, start_ms, end_ms)
    earlier: list[Part] = []
    if db is not None and until is not None:
        earlier, _ = await run_in_threadpool(parts, db, spec.instrument_id, spec, start_ms, until)
    return Minutes(join(earlier, memory), open_end=not source.flow.down)


def held(source: Collector, start_ms: int, end_ms: int) -> tuple[list[Part], int | None]:
    """The minutes in memory, and up to when the stored ones are needed before them, if at all."""
    memory = [Part(*copied) for copied in source.footprint.copy(start_ms, end_ms)]
    if memory and memory[0].bar.start_ms < start_ms:
        return memory, None
    return memory, memory[0].bar.start_ms + MINUTE if memory else end_ms


# --- heatmap --------------------------------------------------------------------------------------


def heat_seconds(
    db: Session, instrument: str, start_ms: int, end_ms: int, limit: int
) -> list[Column]:
    """Columns by the second. A second that was not proven, or not recorded, is not in it."""
    found: dict[int, Column] = {}
    rows = _heat(instrument, start_ms, end_ms).where(OfHeatmapMinute.seconds.is_not(None))
    done: int | None = None
    for row in db.execute(
        rows.with_only_columns(OfHeatmapMinute.start_ms, OfHeatmapMinute.seconds)
    ):
        if len(found) >= limit and row.start_ms != done:
            break
        done = row.start_ms
        for column in unpack_seconds(row.seconds):
            if start_ms <= column.start_ms < end_ms:
                found.setdefault(column.start_ms, column)
    return [found[at] for at in sorted(found)][:limit]


def heat_minutes(
    db: Session, instrument: str, start_ms: int, end_ms: int, limit: int, value: Value
) -> list[tuple[Column, int]]:
    """One column a minute, each with the number of its seconds that were known."""
    found: dict[int, tuple[Column, int]] = {}
    rows = _heat(instrument, start_ms, end_ms).with_only_columns(
        OfHeatmapMinute.start_ms, OfHeatmapMinute.known_seconds, OfHeatmapMinute.summary
    )
    for row in db.execute(rows):
        best = found.get(row.start_ms)
        if best is None and len(found) >= limit:
            break
        if best is None or row.known_seconds > best[1]:  # shared by two recordings: the fuller
            sample = unpack_summary(row.summary).sample(value)
            found[row.start_ms] = (Column(row.start_ms, sample), row.known_seconds)
    return list(found.values())


def _heat(instrument: str, start_ms: int, end_ms: int) -> Any:
    return (
        select(OfHeatmapMinute)
        .where(
            OfHeatmapMinute.instrument_id == instrument,
            OfHeatmapMinute.start_ms > start_ms - MINUTE,
            OfHeatmapMinute.start_ms < end_ms,
        )
        .order_by(OfHeatmapMinute.start_ms, OfHeatmapMinute.session_id)
    )


# --- trades ---------------------------------------------------------------------------------------


@dataclass
class StoredTrades:
    trades: list[TradePrint]
    backfilled: set[int] = field(default_factory=set)


def trades(
    db: Session,
    folder: Path,
    instrument: str,
    start_ms: int,
    end_ms: int,
    limit: int,
    after: int = 0,
    least: int = 0,
) -> StoredTrades:
    """Trades from the finished files, oldest first, each once. The running hour is not in them."""
    files = db.scalars(
        select(OfFile)
        .join(OfRecording, OfRecording.id == OfFile.session_id)
        .where(
            OfRecording.instrument_id == instrument,
            OfFile.kind == "trade",
            OfFile.last_ms >= start_ms,
            OfFile.first_ms < end_ms,
            OfFile.last_id > after,
        )
        .order_by(OfFile.first_id)
    )
    wanted = (
        (ds.field("exchange_ms") >= start_ms)
        & (ds.field("exchange_ms") < end_ms)
        & (ds.field("trade_id") > after)
        & (ds.field("qty_steps") >= least)
    )
    found: dict[int, dict[str, Any]] = {}
    for info in files:
        path = folder / info.path
        if not path.is_file():
            continue  # deleted between the two steps
        # Later files begin with a higher number, so nothing in them can come before these.
        if len(found) >= limit and sorted(found)[limit - 1] < info.first_id:
            break
        for row in pq.read_table(path, filters=wanted).to_pylist():
            found.setdefault(row["trade_id"], row)
    out = StoredTrades([])
    for number in sorted(found)[:limit]:
        row = found[number]
        out.trades.append(trade_print(row))
        if row["backfilled"]:
            out.backfilled.add(number)
    return out
