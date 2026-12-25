"""Stores the paper trades of the desk and runs it on the live feed (OF-1202).

A run is its own account in the contract's quote currency. It goes on after a restart from its
stored state, waits while its contract's feed is not running, and ends only when it is stopped.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.backtest.metrics import compute_metrics
from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db.models import OfRun, OfRunNote, OfRunTrade
from app.live.controls import global_kill_on
from app.orderflow import signals
from app.orderflow.collector import Collector, instrument_view
from app.orderflow.paper import CLOSED_BY_OWNER, Decision, Desk, Note, Settings, State, Trade
from app.orderflow.strategy_alert import Watched, watched
from app.orderflow.types import InstrumentSpec
from app.paper.risk import RULE_GLOBAL_KILL

log = logging.getLogger(__name__)

MOST_RUNS = 3  # live paper runs on this server
ZERO = Decimal(0)
Sessions = Callable[[], Session]


# --- storage --------------------------------------------------------------------------------------


def contract_of(run: OfRun) -> InstrumentSpec:
    """The contract as it was when the run began."""
    text = dict(run.contract)
    text.pop("instrument_id", None)
    for name in ("tick_size", "step_size", "contract_multiplier"):
        text[name] = Decimal(text[name])
    return InstrumentSpec(**text)


def create(
    db: Session,
    user_id: str,
    chosen: Watched,
    spec: InstrumentSpec,
    settings: Settings,
    *,
    kind: str,
    from_ms: int,
    to_ms: int | None = None,
) -> OfRun:
    run = OfRun(
        user_id=user_id,
        strategy_version_id=chosen.version_id,
        kind=kind,
        status="running",
        message="",
        instrument_id=spec.instrument_id,
        contract=instrument_view(spec),
        settings=settings.model_dump(mode="json"),
        from_ms=from_ms,
        to_ms=to_ms,
    )
    db.add(run)
    db.commit()
    return run


def store(
    db: Session, run_id: str, trades: Sequence[Trade], notes: Sequence[Note], state: State
) -> OfRun | None:
    """The new records and the state they lead to, together or not at all. None: the run was
    deleted meanwhile. The caller commits."""
    run = db.get(OfRun, run_id)
    if run is None:
        return None
    db.add_all(OfRunTrade(run_id=run_id, **asdict(trade)) for trade in trades)
    db.add_all(OfRunNote(run_id=run_id, **asdict(note)) for note in notes)
    run.state = state.model_dump(mode="json")
    return run


# --- the live feed --------------------------------------------------------------------------------


@dataclass
class LiveRun:
    id: str
    user_id: str
    chosen: Watched
    desk: Desk
    trades: list[Trade] = field(default_factory=list)  # not stored yet
    notes: list[Note] = field(default_factory=list)
    problem: str = ""
    dropped: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class PaperRuns:
    """The paper runs of the live feed. All of it is called on the feed's event loop."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions
        self.live: dict[str, LiveRun] = {}
        self._work: set[asyncio.Task[None]] = set()

    def _on(self, source: Collector) -> list[LiveRun]:
        return [run for run in self.live.values() if run.desk.spec == source.instrument]

    def quote(self, source: Collector, at_ms: int) -> None:
        """The proven book changed."""
        waiting = [run for run in self._on(source) if not run.desk.idle]
        if not waiting:
            return
        quote = signals.quote_of(source, at_ms)
        if quote is None:
            return
        for run in waiting:
            try:
                run.desk.quote(quote)
            except Exception:  # the feed must go on, and the log must tell
                self._failed(run, "a paper trade could not be worked out; see the server log")
            if run.desk.trades or run.desk.notes or run.desk.done:
                self._start(self._save(run))

    def minutes_over(self, source: Collector, before_ms: int, now_ms: int) -> None:
        """Bars ended. After a break of the feed only the last one counts, if it is not too old."""
        for run in self._on(source):
            end = now_ms - now_ms % run.chosen.length_ms
            if run.desk.done:
                self._start(self._save(run))
            elif end > before_ms:
                run.desk.bar_over(end)
                holding = run.desk.state.position is not None
                try:
                    moment = signals.Moment.of(source, run.chosen.dsl, end, holding)
                except Exception:
                    self._failed(run, "a bar could not be read; see the server log")
                    run.desk.answer(end, None)
                    continue
                self._start(self._check(run, moment))

    def _failed(self, run: LiveRun, problem: str) -> None:
        log.exception("order flow paper run %s", run.id)
        run.problem = problem

    def _start(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self._work.add(task)
        task.add_done_callback(self._work.discard)

    async def _check(self, run: LiveRun, moment: signals.Moment) -> None:
        def work() -> tuple[Decision, tuple[str, str] | None]:
            with self._sessions() as db:
                decision = moment.decide(run.chosen.dsl, db)
                halt = None
                if global_kill_on(db):
                    halt = (RULE_GLOBAL_KILL, "the global kill switch is on")
                return decision, halt

        try:
            decision, halt = await asyncio.to_thread(work)
        except Exception:
            self._failed(run, "a bar could not be checked; see the server log")
            run.desk.answer(moment.end_ms, None)
        else:
            run.problem = ""
            run.desk.answer(moment.end_ms, decision, halt)
        await self._save(run)

    async def _save(self, run: LiveRun) -> None:
        async with run.lock:
            if run.dropped:
                return
            trades, notes = run.desk.take()
            run.trades += trades
            run.notes += notes
            trades, notes = list(run.trades), list(run.notes)
            state, done = run.desk.state.model_copy(deep=True), run.desk.done

            def work() -> bool:
                with self._sessions() as db:
                    row = store(db, run.id, trades, notes, state)
                    if row is None:
                        return False
                    if done:
                        row.status, row.ended_at = "ended", now_utc()
                    elif state.closing:
                        row.status = "closing"
                    db.commit()
                    return True

            try:
                there = await asyncio.to_thread(work)
            except Exception:  # tried again at the next bar; nothing is lost meanwhile
                self._failed(run, "the last trades could not be stored yet; it is tried again")
                return
            del run.trades[: len(trades)], run.notes[: len(notes)]
            if done or not there:
                self.drop(run.id)

    def add(self, run_id: str, user_id: str, chosen: Watched, desk: Desk) -> None:
        self.live[run_id] = LiveRun(run_id, user_id, chosen, desk)

    def check_room(self) -> None:
        if len(self.live) >= MOST_RUNS:
            raise ValidationError(f"{MOST_RUNS} paper runs are open already; stop one first")

    async def stop(self, run_id: str) -> None:
        """No more entries. An open position closes at the next proven price."""
        run = self.live.get(run_id)
        if run is not None:
            run.desk.close(CLOSED_BY_OWNER)
            await self._save(run)

    def drop(self, run_id: str) -> None:
        run = self.live.pop(run_id, None)
        if run is not None:
            run.dropped = True

    async def settle(self) -> None:
        """Until nothing is being checked or stored."""
        while self._work:
            await asyncio.gather(*self._work, return_exceptions=True)

    async def flush(self) -> None:
        """Before the server stops: every run's state as it is now."""
        await self.settle()
        for run in list(self.live.values()):
            await self._save(run)

    def resume(self, db: Session) -> None:
        """After a restart the open runs go on; a backtest that was cut off has failed."""
        for row in db.scalars(select(OfRun).where(OfRun.status.in_(("running", "closing")))):
            if row.kind == "backtest":
                _fail(row, "the server was restarted")
                continue
            try:
                chosen = watched(db, row.strategy_version_id)
                state = State.model_validate(row.state) if row.state else None
                settings = Settings.model_validate(row.settings)
                desk = Desk(contract_of(row), chosen.dsl, settings, state)
            except Exception:
                log.exception("order flow paper run %s cannot go on", row.id)
                _fail(row, "it could not be continued after a restart; see the server log")
                continue
            self.add(row.id, row.user_id, chosen, desk)
        db.commit()


def _fail(run: OfRun, why: str) -> None:
    run.status, run.message, run.ended_at = "failed", why, now_utc()


# --- the report -----------------------------------------------------------------------------------


@dataclass
class _Result:
    """What `compute_metrics` reads. Equity counts finished trades only."""

    trades: Sequence[Any]
    equity: Sequence[tuple[datetime, Decimal]]
    final_equity: Decimal
    turnover: Decimal
    bars_in_position: int = 0


@dataclass(frozen=True)
class _Money:
    gross_pnl: Decimal
    costs: Decimal
    net_pnl: Decimal


# Yearly figures and a Sharpe ratio say nothing over a few days, so they are not given.
KEPT = (
    "initial_capital",
    "final_equity",
    "net_pnl",
    "gross_pnl",
    "total_costs",
    "net_return",
    "max_drawdown",
    "number_of_trades",
    "win_rate",
    "profit_factor",
    "expectancy",
    "avg_win",
    "avg_loss",
    "payoff_ratio",
)


def _sum(rows: Sequence[OfRunTrade], name: str) -> Decimal:
    return sum((getattr(row, name) for row in rows), ZERO)


def report(trades: Sequence[OfRunTrade], capital: Decimal) -> dict[str, Any]:
    """The definitions of docs/18, on finished trades."""
    equity, at = [(now_utc(), capital)], capital
    for trade in trades:
        at += trade.net
        equity.append((equity[0][0], at))
    kept = [_Money(t.gross, t.fees + t.funding, t.net) for t in trades]
    figures = compute_metrics(_Result(kept, equity, at, ZERO), capital, 60)

    def split(name: str, label: Callable[[OfRunTrade], str]) -> list[dict[str, Any]]:
        groups: dict[str, list[OfRunTrade]] = {}
        for trade in trades:
            groups.setdefault(label(trade), []).append(trade)
        return [
            {
                name: key,
                "trades": len(rows),
                "won": sum(row.net > 0 for row in rows),
                "net": _sum(rows, "net"),
            }
            for key, rows in sorted(groups.items())
        ]

    return {name: figures[name] for name in KEPT} | {
        "won": sum(t.net > 0 for t in trades),
        "fees": _sum(trades, "fees"),
        "funding": _sum(trades, "funding"),
        "spread_cost": _sum(trades, "spread_cost"),
        "slippage_cost": _sum(trades, "slippage_cost"),
        "held_seconds": sum(t.exit_ms - t.entry_ms for t in trades) // 1000,
        "by_side": split("side", lambda t: t.side),
        "by_exit": split("reason", lambda t: t.exit_reason),
    }


def trades_of(db: Session, run_id: str) -> list[OfRunTrade]:
    query = select(OfRunTrade).where(OfRunTrade.run_id == run_id).order_by(OfRunTrade.seq)
    return list(db.scalars(query))


def notes_of(db: Session, run_id: str, most: int = 100) -> list[OfRunNote]:
    """The newest first."""
    query = select(OfRunNote).where(OfRunNote.run_id == run_id)
    return list(db.scalars(query.order_by(OfRunNote.seq.desc()).limit(most)))


def totals(db: Session, run_ids: Sequence[str]) -> dict[str, tuple[int, Decimal]]:
    """Number of trades and their net result, by run."""
    query = (
        select(OfRunTrade.run_id, func.count(), func.sum(OfRunTrade.net))
        .where(OfRunTrade.run_id.in_(run_ids))
        .group_by(OfRunTrade.run_id)
    )
    return {run_id: (count, Decimal(net)) for run_id, count, net in db.execute(query)}
