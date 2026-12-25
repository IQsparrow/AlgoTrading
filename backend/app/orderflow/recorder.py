"""Stores what the running feed sees: raw events in files, minutes and faults in the database.

The collector hands over each event and goes on at once. Every few seconds the waiting events are
written in a thread, so neither a slow disk nor a slow database can delay the book. If they fall
too far behind, or the disk is nearly full, the recording ends and says why; nothing is dropped
in silence. A database that is away for a while only delays the minutes: they wait in memory.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import now_utc
from app.db.models import (
    OfFile,
    OfHeatmapMinute,
    OfInstrument,
    OfMinute,
    OfQualityEvent,
    OfRecording,
)
from app.orderflow.collector import Collector
from app.orderflow.files import (
    FORMAT_VERSION,
    FileInfo,
    RawFiles,
    Row,
    depth_row,
    leftovers,
    snapshot_row,
    to_parquet,
    trade_row,
)
from app.orderflow.flow import DAY, MINUTE
from app.orderflow.heatmap import KEEP_SECONDS, Column
from app.orderflow.packing import pack_levels, pack_seconds, pack_summary
from app.orderflow.quality import QualityEvent
from app.orderflow.types import DepthSnapshot, DepthUpdate, InstrumentSpec, TradePrint

log = logging.getLogger(__name__)

FLUSH_SECONDS = 5.0
MAX_WAITING = 200_000  # events; at a hundred a second more than half an hour
MAX_WAITING_MINUTES = 2_000  # stored minutes the database has not taken yet
SETTLE_MS = 3_000  # a minute is stored this long after its end, for trades that arrive late
GB = 1_000_000_000

Sessions = Callable[[], Session]


@dataclass(frozen=True)
class Limits:
    folder: Path
    warn_free: int = 10 * GB
    stop_free: int = 5 * GB

    @classmethod
    def of(cls, settings: Settings) -> Limits:
        return cls(
            Path(settings.orderflow_data_dir) / "raw",
            int(settings.orderflow_disk_warn_gb * GB),
            int(settings.orderflow_disk_stop_gb * GB),
        )


def free_bytes(folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(folder).free


@dataclass
class _Totals:
    """Rows for the database, in the order they came. The newest version of a row wins."""

    minutes: dict[int, dict[str, Any]] = field(default_factory=dict)
    heat: dict[int, list[Column]] = field(default_factory=dict)
    faults: dict[int, QualityEvent] = field(default_factory=dict)

    def add(self, other: _Totals) -> None:
        self.minutes.update(other.minutes)
        self.heat.update(other.heat)
        self.faults.update(other.faults)

    def __len__(self) -> int:
        return len(self.minutes) + len(self.heat)


class Recorder:
    """One recording session. It belongs to one collector and is used once."""

    def __init__(
        self,
        collector: Collector,
        sessions: Sessions,
        limits: Limits,
        *,
        flush_seconds: float = FLUSH_SECONDS,
        max_waiting: int = MAX_WAITING,
        free: Callable[[Path], int] = free_bytes,
    ) -> None:
        self.collector = collector
        self.session_id = uuid.uuid4().hex
        self.started_at = now_utc()
        self.status = "recording"
        self.end_reason = ""
        self.rows = {"depth": 0, "snapshot": 0, "trade": 0}  # written to files
        self.stored_minutes = 0
        self.last_write_at: datetime | None = None
        self.last_error = ""  # of the database; the files go on
        self.free: int | None = None
        self.limits = limits
        self._sessions = sessions
        self._flush_seconds = flush_seconds
        self._max_waiting = max_waiting
        self._free = free
        self._seq = 0
        self._waiting: dict[str, list[Row]] = {"depth": [], "snapshot": [], "trade": []}
        self._spec: InstrumentSpec | None = None
        self._files: RawFiles | None = None
        self._totals = _Totals()  # only the writing thread touches it
        self._opened = False
        self._known_minutes: dict[int, int] = {}  # minute: its change number when it was stored
        self._heat_to = 0
        self._known_faults: dict[int, tuple[Any, ...]] = {}
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._failure: tuple[str, str] | None = None
        collector.sink = self

    # --- called by the collector --------------------------------------------------------------

    @property
    def waiting(self) -> int:
        return sum(len(rows) for rows in self._waiting.values())

    def _take(self, kind: str, row: Row) -> None:
        if self._failure is not None or self.status != "recording":
            return
        self._waiting[kind].append(row)
        self._seq += 1
        if self.waiting > self._max_waiting:
            self._fail("recorder", "events came faster than they could be stored")

    def depth(self, update: DepthUpdate) -> None:
        self._take("depth", depth_row(self._seq, update))

    def snapshot(self, snapshot: DepthSnapshot) -> None:
        self._take("snapshot", snapshot_row(self._seq, snapshot))

    def trade(self, trade: TradePrint, backfilled: bool) -> None:
        self._take("trade", trade_row(self._seq, trade, backfilled))

    async def last_trade(self, instrument: InstrumentSpec) -> tuple[int, int] | None:
        """The last trade stored for this contract, so the space since then can be fetched."""
        try:
            return await asyncio.to_thread(self._last_trade, instrument)
        except SQLAlchemyError:
            log.warning("the last recorded trade could not be read; the feed begins on its own")
            return None

    def _last_trade(self, spec: InstrumentSpec) -> tuple[int, int] | None:
        since = int((now_utc() - timedelta(days=1)).timestamp() * 1000)
        with self._sessions() as db:
            found = db.execute(
                select(OfMinute.last_id, OfMinute.start_ms)
                .join(OfInstrument, OfInstrument.id == OfMinute.instrument_id)
                .where(
                    OfInstrument.venue == spec.venue,
                    OfInstrument.symbol == spec.symbol,
                    OfMinute.start_ms >= since,
                )
                .order_by(OfMinute.last_id.desc())
                .limit(1)
            ).first()
        return None if found is None else (found[0], found[1])

    # --- the writing loop ---------------------------------------------------------------------

    def _fail(self, kind: str, reason: str) -> None:
        if self._failure is None:
            self._failure = (kind, reason)
            self._stop.set()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            while not self._stop.is_set():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), self._flush_seconds)
                if not self._stop.is_set():
                    await self._flush()
        except Exception:  # a bug must show on screen, not end the recording in silence
            log.exception("order flow recorder failed")
            self._fail("recorder", "the recorder failed; see the server log")
        if self._failure is not None:
            await self._end("failed", self._failure[1])

    async def finish(self, reason: str) -> None:
        """Write what is left and close, after the collector has stopped."""
        self._stop.set()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
        if self.status == "recording":
            await self._end("ended", reason)

    async def _flush(self, last: bool = False) -> None:
        self._spec = self.collector.instrument
        if self._spec is None:
            return  # not connected yet, so nothing came
        waiting, self._waiting = self._waiting, {kind: [] for kind in self._waiting}
        now = int(now_utc().timestamp() * 1000)
        await asyncio.to_thread(self._write, waiting, self._collect(last), now)

    async def _end(self, status: str, reason: str) -> None:
        if self._failure is not None:
            status, reason = "failed", self._failure[1]
            now = int(now_utc().timestamp() * 1000)
            self.collector.quality.note(self._failure[0], reason, now, now, state="lost")
        if self.collector.sink is self:
            self.collector.sink = None
        await self._flush(last=True)
        if self._failure is not None:  # it may have failed only now, on the last write
            status, reason = "failed", self._failure[1]
        self.status, self.end_reason = status, reason[:200]
        if self._spec is not None:
            await asyncio.to_thread(self._close)

    def _collect(self, last: bool) -> _Totals:
        """What changed since the last time. On the event loop, so it is one moment."""
        out = _Totals()
        settled = self.collector.venue_now() - SETTLE_MS
        kept: dict[int, int] = {}
        for changed, bar, levels in self.collector.footprint.minutes():
            start = bar.start_ms
            before = self._known_minutes.get(start)
            if before == changed or not (last or start + MINUTE <= settled):
                if before is not None:
                    kept[start] = before
                continue
            kept[start] = changed
            out.minutes[start] = {
                name: getattr(bar, name)
                for name in ("open", "high", "low", "close", "buy", "sell", "trades")
            } | {
                "first_id": bar.first_id,
                "last_id": bar.last_id,
                "levels": pack_levels(levels),
            }
        self._known_minutes = kept

        heat = self.collector.heat
        ready = heat.settled_ms // MINUTE * MINUTE
        for column in heat.after(self._heat_to - 1, KEEP_SECONDS):
            start = column.start_ms - column.start_ms % MINUTE
            if last or start < ready:
                out.heat.setdefault(start, []).append(column)
        if out.heat:
            self._heat_to = max(out.heat) + MINUTE

        for fault in self.collector.quality.events:
            now = (fault.state, fault.ended_ms, fault.repeats, fault.detail)
            if self._known_faults.get(fault.number) != now:
                self._known_faults[fault.number] = now
                out.faults[fault.number] = replace(fault)
        return out

    # --- in a thread ----------------------------------------------------------------------------

    def _write(self, waiting: dict[str, list[Row]], totals: _Totals, now_ms: int) -> None:
        assert self._spec is not None
        try:
            if self._files is None:
                self._files = RawFiles(self.limits.folder, self._spec, self.session_id)
            self.free = self._free(self.limits.folder)
            for kind, rows in waiting.items():
                self._files.write(kind, rows, now_ms)
                self.rows[kind] += len(rows)
            self.last_write_at = now_utc()
            if self.free < self.limits.stop_free:
                self._fail("disk", f"only {self.free / GB:.1f} GB of disk space is left")
        except OSError as exc:
            self._fail("disk", f"the disk refused a write ({exc.strerror or type(exc).__name__})")
        self._totals.add(totals)
        self._store()
        if len(self._totals) > MAX_WAITING_MINUTES:
            self._fail("recorder", "the database took no data for too long")

    def _store(self) -> bool:
        """Everything waiting for the database, in one transaction. It stays when that fails."""
        assert self._spec is not None and self._files is not None
        waiting, files = self._totals, list(self._files.finished)
        if self._opened and not (len(waiting) or waiting.faults or files):
            return True
        try:
            with self._sessions() as db:
                instrument_id = instrument_row(db, self._spec, now_utc()).id
                if not self._opened:
                    self._open(db, instrument_id)
                key = {"instrument_id": instrument_id, "session_id": self.session_id}
                for start, minute in waiting.minutes.items():
                    db.merge(OfMinute(**key, start_ms=start, **minute))
                for start, columns in waiting.heat.items():
                    db.merge(
                        OfHeatmapMinute(
                            **key,
                            start_ms=start,
                            known_seconds=len(columns),
                            seconds=pack_seconds(columns),
                            summary=pack_summary(columns),
                        )
                    )
                for fault in waiting.faults.values():
                    db.merge(_fault_row(self.session_id, fault))
                for info in files:
                    add_file(db, info)
                db.commit()
        except SQLAlchemyError as exc:
            self.last_error = f"the database did not answer ({type(exc).__name__})"
            log.warning("order flow totals not stored yet: %s", type(exc).__name__)
            return False
        self._opened, self.last_error = True, ""
        self.stored_minutes += len(waiting.minutes)
        self._totals = _Totals()
        del self._files.finished[: len(files)]
        return True

    def _open(self, db: Session, instrument_id: str) -> None:
        before = db.scalars(
            select(OfRecording)
            .where(OfRecording.instrument_id == instrument_id, OfRecording.ended_at.is_not(None))
            .order_by(OfRecording.ended_at.desc())
            .limit(1)
        ).first()
        db.add(
            OfRecording(
                id=self.session_id,
                instrument_id=instrument_id,
                started_at=self.started_at,
                format_version=FORMAT_VERSION,
            )
        )
        db.flush()
        if before is not None and before.ended_at is not None:
            # Number 0: the collector's own faults begin at 1.
            db.add(
                OfQualityEvent(
                    session_id=self.session_id,
                    number=0,
                    kind="not_recorded",
                    detail=f"Nothing was recorded: {before.end_reason or before.status}"[:300],
                    state="lost",
                    started_ms=_ms(before.ended_at),
                    ended_ms=_ms(self.started_at),
                )
            )

    def _close(self) -> None:
        if self._files is None:
            return
        try:
            self._files.close()
        except OSError as exc:
            self.status = "failed"
            self.end_reason = f"a file could not be closed ({exc.strerror or type(exc).__name__})"
            self._files.abandon()  # the next start turns it into a file
        if not self._store():
            return  # the next start closes the session
        with contextlib.suppress(SQLAlchemyError), self._sessions() as db:
            db.execute(
                update(OfRecording)
                .where(OfRecording.id == self.session_id)
                .values(status=self.status, end_reason=self.end_reason, ended_at=now_utc())
            )
            db.commit()

    def view(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "status": self.status,
            "started_at": self.started_at.isoformat(timespec="milliseconds"),
            "end_reason": self.end_reason,
            "rows": dict(self.rows),
            "waiting": self.waiting,
            "waiting_limit": self._max_waiting,
            "stored_minutes": self.stored_minutes,
            "last_write_at": None
            if self.last_write_at is None
            else self.last_write_at.isoformat(timespec="milliseconds"),
            "error": self.last_error,
        }


def _ms(moment: datetime) -> int:
    if moment.tzinfo is None:  # SQLite forgets the zone; everything stored is UTC
        moment = moment.replace(tzinfo=UTC)
    return round(moment.timestamp() * 1000)


def _fault_row(session_id: str, fault: QualityEvent) -> OfQualityEvent:
    return OfQualityEvent(
        session_id=session_id,
        number=fault.number,
        kind=fault.kind,
        detail=fault.detail[:300],
        state=fault.state,
        started_ms=fault.started_ms,
        ended_ms=fault.ended_ms,
        from_id=fault.from_id,
        to_id=fault.to_id,
        repeats=fault.repeats,
    )


def instrument_row(db: Session, spec: InstrumentSpec, now: datetime) -> OfInstrument:
    row = db.scalars(
        select(OfInstrument).where(
            OfInstrument.venue == spec.venue,
            OfInstrument.symbol == spec.symbol,
            OfInstrument.tick_size == spec.tick_size,
            OfInstrument.step_size == spec.step_size,
        )
    ).first()
    if row is None:
        row = OfInstrument(
            venue=spec.venue,
            symbol=spec.symbol,
            instrument_type=spec.instrument_type,
            base_asset=spec.base_asset,
            quote_asset=spec.quote_asset,
            tick_size=spec.tick_size,
            step_size=spec.step_size,
            contract_multiplier=spec.contract_multiplier,
            data_source=spec.data_source,
            simulated=spec.simulated,
            first_seen=now,
        )
        db.add(row)
    row.last_seen = now
    db.flush()
    return row


def add_file(db: Session, info: FileInfo) -> None:
    db.add(OfFile(**{name: getattr(info, name) for name in info.__dataclass_fields__}))


def recover(sessions: Sessions, folder: Path) -> int:
    """At server start: close the recordings a stopped server left open. Returns how many."""
    with sessions() as db:
        open_ones = {r.id: r for r in db.scalars(select(OfRecording).where(_is_open()))}
        ends = {key: _ms(row.started_at) for key, row in open_ones.items()}
        for part in leftovers(folder):
            try:
                info = to_parquet(folder, part)
            except (OSError, ValueError, KeyError):
                log.exception("an unfinished order flow file could not be read: %s", part.name)
                continue
            if info is None:
                continue
            if db.get(OfRecording, info.session_id) is None:
                log.warning("order flow file without a recording in the database: %s", info.path)
                continue
            add_file(db, info)
            if info.session_id in ends:
                ends[info.session_id] = max(ends[info.session_id], info.last_ms)
        for key, row in open_ones.items():
            row.status = "interrupted"
            row.end_reason = "the server stopped without closing the recording"
            row.ended_at = datetime.fromtimestamp(ends[key] / 1000, tz=UTC)
        db.commit()
    return len(open_ones)


def _is_open() -> Any:
    return OfRecording.status == "recording"


@dataclass(frozen=True)
class Keep:
    """Days each kind of data is kept; 0 keeps it."""

    raw: int
    heatmap: int
    totals: int

    @classmethod
    def of(cls, settings: Settings) -> Keep:
        return cls(
            settings.orderflow_raw_keep_days,
            settings.orderflow_heatmap_keep_days,
            settings.orderflow_totals_keep_days,
        )


def purge(sessions: Sessions, folder: Path, keep: Keep, now: datetime) -> dict[str, int]:
    """Delete what is older than its limit. A pinned recording keeps everything."""
    today = _ms(now)
    removed = {"files": 0, "seconds": 0, "minutes": 0}
    with sessions() as db:
        free_to_go = select(OfRecording.id).where(OfRecording.pinned.is_(False))
        if keep.raw:
            old = db.scalars(
                select(OfFile).where(
                    OfFile.last_ms < today - keep.raw * DAY, OfFile.session_id.in_(free_to_go)
                )
            ).all()
            for row in old:
                (folder / row.path).unlink(missing_ok=True)
                db.delete(row)
                db.commit()  # one by one: the index never names a file that is gone
                removed["files"] += 1
        if keep.heatmap:
            done = db.execute(
                update(OfHeatmapMinute)
                .where(
                    OfHeatmapMinute.start_ms < today - keep.heatmap * DAY,
                    OfHeatmapMinute.seconds.is_not(None),
                    OfHeatmapMinute.session_id.in_(free_to_go),
                )
                .values(seconds=None)
                .execution_options(synchronize_session=False)
            )
            removed["seconds"] = int(done.rowcount)  # type: ignore[attr-defined]
        if keep.totals:
            for table in (OfMinute, OfHeatmapMinute):
                gone = db.query(table).filter(
                    table.start_ms < today - keep.totals * DAY, table.session_id.in_(free_to_go)
                )
                removed["minutes"] += gone.delete(synchronize_session=False)
        db.commit()
    return removed


def storage(limits: Limits, free: Callable[[Path], int] = free_bytes) -> dict[str, Any]:
    left = free(limits.folder)
    state = "stop" if left < limits.stop_free else "low" if left < limits.warn_free else "ok"
    return {
        "free_bytes": left,
        "warn_below_bytes": limits.warn_free,
        "stop_below_bytes": limits.stop_free,
        "state": state,
    }
