"""Paper trades over recorded data (OF-1203): the replay engine drives the same desk that trades
the live feed, so the same recording always gives the same trades.

It runs as a process of its own (`python -m app.orderflow.backtest <run id>`), because it works as
fast as it can and must not slow the live feed down. It reads files and never connects to a venue.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db.models import OfInstrument, OfRun
from app.orderflow import signals
from app.orderflow.collector import iso
from app.orderflow.flow import DAY
from app.orderflow.paper import Desk, Note, Settings, Trade
from app.orderflow.recorded import WARM_TRADES_MS, Part, parts
from app.orderflow.replay import ReplayEngine
from app.orderflow.runs import Sessions, contract_of, store
from app.orderflow.strategy_alert import watched

log = logging.getLogger(__name__)

BEAT_SECONDS = 1.0  # between two reports of progress; a cancelled run is noticed then
LOOK_EVERY = 500  # events
MOST_GAPS = 50


class Cancelled(Exception):
    pass


def recorded(db: Session, folder: Path, instrument: str, start_ms: int, end_ms: int) -> list[Part]:
    """What a run over this time needs: some hours before it as well."""
    return parts(
        db, folder, instrument, min(start_ms - start_ms % DAY, start_ms - WARM_TRADES_MS), end_ms
    )


def gaps(found: Sequence[Part], start_ms: int, end_ms: int) -> list[tuple[int, int]]:
    """The stretches of the time without a recorded book."""
    out, at = [], start_ms
    for first, last in sorted(span for part in found for span in part.spans()):
        if last < start_ms or first > end_ms:
            continue
        if first > at:
            out.append((at, first))
        at = max(at, last)
    if at < end_ms:
        out.append((at, end_ms))
    return [(first, last) for first, last in out if last - first >= 1000]


def fingerprint(trades: Sequence[Trade], notes: Sequence[Note]) -> str:
    """Equal for equal results, whichever way they came about."""
    content = [[asdict(t) for t in trades], [asdict(n) for n in notes]]
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()


def play(
    desk: Desk,
    found: list[Part],
    db: Session,
    start_ms: int,
    end_ms: int,
    beat: Callable[[int], None] = lambda _: None,
) -> tuple[list[Trade], list[Note]]:
    """Every bar that ends inside the time is decided on, and what is open at the end is closed."""
    engine = ReplayEngine(desk.spec, found, start_ms)
    length = signals.length_of(desk.dsl)
    seen = 0

    def quote(at_ms: int) -> None:
        if not desk.idle:
            now = signals.quote_of(engine, at_ms)
            if now is not None:
                desk.quote(now)

    def minutes_over(before_ms: int, now_ms: int) -> None:
        end = now_ms - now_ms % length
        if end > before_ms:
            desk.bar_over(end)
            holding = desk.state.position is not None
            desk.answer(end, signals.Moment.of(engine, desk.dsl, end, holding).decide(desk.dsl, db))

    def look() -> bool:
        nonlocal seen
        seen += 1
        if seen % LOOK_EVERY == 0:
            beat(engine.now)
        return False

    engine.advance(start_ms, look)
    engine.on_book, engine.on_minute = quote, minutes_over
    engine.advance(end_ms, look)
    desk.finish()
    return desk.take()


def execute(sessions: Sessions, folder: Path, run_id: str) -> None:
    """Works on a run that stands as `running`, and writes how it ended."""
    with sessions() as db:
        run = db.get(OfRun, run_id)
        if run is None or run.status != "running" or run.to_ms is None:
            return
        try:
            _execute(sessions, db, folder, run)
        except Cancelled:
            db.rollback()
        except Exception as exc:
            log.exception("order flow backtest %s failed", run_id)
            db.rollback()
            gone = isinstance(exc, FileNotFoundError)
            why = "a recorded file was deleted" if gone else "see the server log"
            _end(db, run_id, "failed", f"the backtest failed: {why}")
            db.commit()


def _end(db: Session, run_id: str, status: str, message: str = "") -> bool:
    """False if the run was cancelled or deleted meanwhile."""
    done = db.execute(
        update(OfRun)
        .where(OfRun.id == run_id, OfRun.status == "running")
        .values(status=status, message=message, ended_at=now_utc())
    )
    return bool(done.rowcount)  # type: ignore[attr-defined]


def _execute(sessions: Sessions, db: Session, folder: Path, run: OfRun) -> None:
    run_id, start, end = run.id, run.from_ms, run.to_ms
    assert end is not None
    spec = contract_of(run)
    row = db.scalars(
        select(OfInstrument).where(
            OfInstrument.venue == spec.venue,
            OfInstrument.symbol == spec.symbol,
            OfInstrument.tick_size == spec.tick_size,
            OfInstrument.step_size == spec.step_size,
        )
    ).one()
    dsl = watched(db, run.strategy_version_id).dsl
    desk = Desk(spec, dsl, Settings.model_validate(run.settings))
    found = recorded(db, folder, row.id, start, end)
    last = time.monotonic()

    def beat(now_ms: int) -> None:
        nonlocal last
        if time.monotonic() - last < BEAT_SECONDS:
            return
        last = time.monotonic()
        with sessions() as other:
            going = other.execute(
                update(OfRun)
                .where(OfRun.id == run_id, OfRun.status == "running")
                .values(done_ms=max(now_ms, start))
            )
            other.commit()
            if not going.rowcount:  # type: ignore[attr-defined]
                raise Cancelled

    trades, notes = play(desk, found, db, start, end, beat)
    if not _end(db, run_id, "ended"):
        raise Cancelled
    stored = store(db, run_id, trades, notes, desk.state)
    assert stored is not None
    holes = gaps(found, start, end)
    result: dict[str, Any] = {
        "fingerprint": fingerprint(trades, notes),
        "unrecorded_seconds": sum(b - a for a, b in holes) // 1000,
        "gaps": [[iso(a), iso(b)] for a, b in holes[:MOST_GAPS]],
        "gaps_more": max(0, len(holes) - MOST_GAPS),
    }
    stored.result, stored.done_ms = result, end
    db.commit()


def launch(run_id: str) -> subprocess.Popen[bytes]:
    """The process that works on it. Its log goes where the server's goes."""
    root = Path(__file__).resolve().parents[2]
    return subprocess.Popen([sys.executable, "-m", "app.orderflow.backtest", run_id], cwd=root)


class Runner:
    """One backtest at a time on this server."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions
        self._process: subprocess.Popen[bytes] | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def check_room(self) -> None:
        if self.busy:
            raise ValidationError("a backtest is running; wait for it or stop it first")

    async def start(self, run_id: str) -> None:
        self._task = asyncio.create_task(self._watch(run_id))

    async def _watch(self, run_id: str) -> None:
        try:
            process = self._process = await asyncio.to_thread(launch, run_id)
            while process.poll() is None:
                await asyncio.sleep(0.3)
        except OSError:
            log.exception("order flow backtest %s could not start", run_id)
        finally:
            self._process = None

        def tidy() -> None:  # it ended without saying how
            with self._sessions() as db:
                _end(db, run_id, "failed", "the backtest stopped unexpectedly; see the server log")
                db.commit()

        await asyncio.to_thread(tidy)

    def close(self) -> None:
        """The server stops."""
        if self._process is not None:
            self._process.terminate()


def main(run_id: str) -> None:
    from app.core.config import get_settings
    from app.db.base import SessionLocal
    from app.orderflow.recorder import Limits

    if hasattr(os, "nice"):
        os.nice(10)
    execute(SessionLocal, Limits.of(get_settings()).folder, run_id)


if __name__ == "__main__":
    main(sys.argv[1])
