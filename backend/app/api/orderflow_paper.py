"""Paper trades and backtests on order flow (docs/orderflow/API_DESIGN.md, section 6).

Everything here is simulated, in the contract's quote currency. There is no route, and no code
behind these routes, that could send an order to a venue or a broker.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.orderflow_analysis import MAX_QUESTION_CHARS, REVIEW, REVIEW_QUESTION, analyse
from app.api.deps import get_current_user
from app.api.orderflow_feed import live_data
from app.api.orderflow_strategy import mine
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.base import get_db
from app.db.models import OfRun, OfRunNote, OfRunTrade, Strategy, StrategyVersion, User
from app.orderflow import history, paper, runs
from app.orderflow.backtest import recorded
from app.orderflow.collector import iso
from app.orderflow.flow import DAY
from app.orderflow.paper import Desk, Settings
from app.orderflow.recorder import Limits
from app.orderflow.service import get_service
from app.orderflow.summary import Fact, NotReadable, clock

router = APIRouter(prefix="/orderflow/runs", tags=["orderflow paper trades"])

MOST_LISTED = 50
MOST_DAYS = 14
REVIEWED = 12  # trades told one by one to the AI
ZERO = Decimal(0)


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    kind: Literal["paper", "backtest"]
    instrument_id: str = Field(min_length=1, max_length=80)
    version_id: str = Field(min_length=1, max_length=64)
    settings: Settings = Field(default_factory=Settings)
    start: AwareDatetime | None = Field(default=None, alias="from")
    end: AwareDatetime | None = Field(default=None, alias="to")


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(default="", max_length=MAX_QUESTION_CHARS)


def _ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.4f}"


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return f"{value:f}"
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _own(db: Session, user: User, run_id: str) -> OfRun:
    run = db.get(OfRun, run_id)
    if run is None or run.user_id != user.id:
        raise NotFoundError("paper run not found", details={"id": run_id})
    return run


def _head(db: Session, rows: list[OfRun]) -> list[dict[str, Any]]:
    names = {
        version_id: (name, number)
        for version_id, number, name in db.execute(
            select(StrategyVersion.id, StrategyVersion.version_int, Strategy.name)
            .join(Strategy, Strategy.id == StrategyVersion.strategy_id)
            .where(StrategyVersion.id.in_({r.strategy_version_id for r in rows}))
        )
    }
    results = runs.totals(db, [r.id for r in rows])
    out = []
    for r in rows:
        name, number = names.get(r.strategy_version_id, ("", 0))
        count, net = results.get(r.id, (0, ZERO))
        out.append(
            {
                "id": r.id,
                "kind": r.kind,
                "status": r.status,
                "message": r.message,
                "strategy": {
                    "version_id": r.strategy_version_id,
                    "version": number,
                    "name": name,
                },
                "instrument": r.contract,
                "settings": r.settings,
                "from": iso(r.from_ms),
                "to": None if r.to_ms is None else iso(r.to_ms),
                "done": None if r.done_ms is None else iso(r.done_ms),
                "created_at": as_utc(r.created_at).isoformat(),
                "ended_at": None if r.ended_at is None else as_utc(r.ended_at).isoformat(),
                "trades": count,
                "net": _money(net),
            }
        )
    return out


def _trade(run: OfRun, t: OfRunTrade) -> dict[str, Any]:
    digits = int(run.contract["price_precision"])
    return {
        "seq": t.seq,
        "side": t.side,
        "qty": f"{t.qty:.{int(run.contract['qty_precision'])}f}",
        "signal_at": iso(t.signal_ms),
        "entry_at": iso(t.entry_ms),
        "entry_price": f"{t.entry_price:.{digits + 1}f}",
        "exit_at": iso(t.exit_ms),
        "exit_price": f"{t.exit_price:.{digits + 1}f}",
        "exit_reason": t.exit_reason,
        "stop": f"{t.stop:.{digits}f}",
        "target": None if t.target is None else f"{t.target:.{digits}f}",
        "unseen_seconds": t.unseen_ms // 1000,
    } | {
        name: _money(getattr(t, name))
        for name in (
            "gross",
            "fees",
            "funding",
            "net",
            "spread_cost",
            "slippage_cost",
            "worst",
            "best",
        )
    }


def _open(run: OfRun) -> dict[str, Any] | None:
    """The open position of a live run, and why it may be waiting."""
    service = get_service()
    live = service.paper.live.get(run.id)
    if live is None:
        return None
    desk, source = live.desk, service.collector
    running = source is not None and source.instrument == desk.spec
    pos, spec = desk.state.position, desk.spec
    position = None
    if pos is not None:
        pnl = desk.open_pnl()
        last = desk.last
        paid = pos.entry_value * spec.tick_size / pos.qty
        position = {
            "side": pos.side,
            "qty": spec.qty_text(pos.qty),
            "entry_at": iso(pos.entry_ms),
            "entry_price": f"{paid:.{spec.price_precision + 1}f}",
            "stop": f"{pos.stop:.{spec.price_precision}f}",
            "trailed": pos.trailed,
            "target": None if pos.target is None else f"{pos.target:.{spec.price_precision}f}",
            "price": None
            if last is None
            else spec.price_text(last.bid if pos.side == paper.LONG else last.ask),
            "priced_at": None if last is None else iso(last.at_ms),
            "result": _money(pnl),  # before fees and funding
            "fee": _money(pos.fee),
            "funding": _money(pos.funding),
        }
    checked = desk.state.checked_ms
    return {
        "feed": running and source is not None and bool(source.view(1)["usable"]),
        "checked": iso(checked) if checked else None,
        "cash": _money(desk.state.cash),
        "position": position,
        "problem": live.problem,
    }


def _view(db: Session, run: OfRun) -> dict[str, Any]:
    trades = runs.trades_of(db, run.id)
    capital = Decimal(str(run.settings["capital"]))
    return _head(db, [run])[0] | {
        "report": _plain(runs.report(trades, capital)),
        "trade_list": [_trade(run, t) for t in trades[::-1]],
        "notes": [
            {"at": iso(n.at_ms), "rule": n.rule, "detail": n.detail}
            for n in runs.notes_of(db, run.id)
        ],
        "result": run.result,
    }


@router.get("")
async def list_runs(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The newest runs of this user, and the assumptions a new one starts with."""

    def work() -> list[dict[str, Any]]:
        query = select(OfRun).where(OfRun.user_id == user.id)
        rows = db.scalars(query.order_by(OfRun.created_at.desc()).limit(MOST_LISTED))
        return _head(db, list(rows))

    return {
        "runs": await run_in_threadpool(work),
        "defaults": Settings().model_dump(mode="json"),
        "funding_hours": paper.FUNDING_MS // 3_600_000,
        "max_days": MOST_DAYS,
    }


@router.post("")
async def start_run(
    body: RunIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """A paper run trades the live feed from now on. A backtest does the same over recorded data."""
    chosen = await run_in_threadpool(mine, db, user, body.version_id)
    paper.refuse(chosen.dsl)
    service = get_service()
    if body.kind == "paper":
        if body.start is not None or body.end is not None:
            raise ValidationError("a paper run begins now; only a backtest has a time")
        source, _ = live_data(body.instrument_id)
        spec = source.instrument
        assert spec is not None
        service.paper.check_room()
        desk = Desk(spec, chosen.dsl, body.settings)
        run = await run_in_threadpool(
            lambda: runs.create(
                db,
                user.id,
                chosen,
                spec,
                body.settings,
                kind="paper",
                from_ms=source.venue_now(),
            )
        )
        service.paper.add(run.id, user.id, chosen, desk)
        return await _answer(db, run)

    if body.start is None or body.end is None:
        raise ValidationError("a backtest needs from and to")
    start, end = _ms(body.start), _ms(body.end)
    if not start < end or end - start > MOST_DAYS * DAY:
        raise ValidationError(f"a backtest covers up to {MOST_DAYS} days, from before to")
    service.backtests.check_room()

    def make() -> OfRun:
        found = history.contract(db, body.instrument_id)
        if found is None:
            raise NotFoundError("nothing is recorded of this instrument")
        row, spec = found
        spans = [
            span
            for part in recorded(db, Limits.of(get_settings()).folder, row.id, start, end)
            for span in part.spans()
            if span[0] <= end and span[1] >= start
        ]
        if not spans:
            raise NotFoundError("no finished recording lies in this time")
        first, last = max(start, min(s for s, _ in spans)), min(end, max(e for _, e in spans))
        return runs.create(
            db,
            user.id,
            chosen,
            spec,
            body.settings,
            kind="backtest",
            from_ms=first,
            to_ms=last,
        )

    run = await run_in_threadpool(make)
    await service.backtests.start(run.id)
    return await _answer(db, run)


async def _answer(db: Session, run: OfRun) -> dict[str, Any]:
    seen = await run_in_threadpool(_view, db, run)
    return seen | {"live": _open(run)}


@router.get("/{run_id}")
async def read_run(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return await _answer(db, await run_in_threadpool(_own, db, user, run_id))


@router.get("/{run_id}/trades/{seq}")
def read_trade(
    run_id: str, seq: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """One trade with the figures at the bar that opened it and at the last bar before its end."""
    run = _own(db, user, run_id)
    trade = db.get(OfRunTrade, (run.id, seq))
    if trade is None:
        raise NotFoundError("trade not found", details={"seq": seq})
    features = {"entry_features": trade.entry_features, "exit_features": trade.exit_features}
    return _trade(run, trade) | features


@router.post("/{run_id}/stop")
async def stop_run(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """No more entries. An open paper position closes at the next proven price."""
    run = await run_in_threadpool(_own, db, user, run_id)
    if run.kind == "paper":
        await get_service().paper.stop(run.id)
    elif run.status == "running":
        run.status, run.ended_at = "cancelled", now_utc()
        await run_in_threadpool(db.commit)
    await run_in_threadpool(db.refresh, run)
    return await _answer(db, run)


@router.delete("/{run_id}")
async def delete_run(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, bool]:
    """The run with its trades, for good. A running one ends without a result."""
    run = await run_in_threadpool(_own, db, user, run_id)
    get_service().paper.drop(run.id)

    def work() -> None:
        for table in (OfRunTrade, OfRunNote):
            db.query(table).filter(table.run_id == run.id).delete(synchronize_session=False)
        db.delete(run)
        db.commit()

    await run_in_threadpool(work)
    return {"deleted": True}


# --- the AI review --------------------------------------------------------------------------------

_ENDS = {"stop loss hit": "stopped out", "trailing stop hit": "stopped out by the trailing stop"}


def _end_words(reason: str) -> str:
    for known, words in _ENDS.items():
        reason = reason.replace(known, words)
    return reason.replace("target hit", "target reached")


def review_facts(run: OfRun, trades: list[OfRunTrade]) -> list[Fact]:
    """The report and the last trades as named figures."""
    seen = runs.report(trades, Decimal(str(run.settings["capital"])))
    unit = run.contract["quote_asset"]
    out: list[Fact] = []

    def add(id_: str, group: str, label: str, value: str | None, why: str = "") -> None:
        out.append(Fact(id_, group, label, value, why))

    def money(id_: str, label: str, value: Decimal | None, why: str = "") -> None:
        add(id_, "Result", label, None if value is None else f"{value:.2f} {unit}", why)

    add("trades", "Result", "Finished trades", str(len(trades)))
    add("won", "Result", "Trades that ended with a gain", str(seen["won"]))
    money("net", "Net result", seen["net_pnl"])
    money("gross", "Result before fees and funding", seen["gross_pnl"])
    money("fees", "Fees", seen["fees"])
    money("funding", "Funding (assumed)", seen["funding"])
    money("spread", "Spread paid, inside the result before costs", seen["spread_cost"])
    money("slippage", "Slippage assumed, inside the result before costs", seen["slippage_cost"])
    money("expectancy", "Average net result of a trade", seen["expectancy"])
    money("avg_win", "Average gain", seen["avg_win"], "no trade ended with a gain")
    money("avg_loss", "Average loss", seen["avg_loss"], "no trade ended with a loss")
    drawdown = f"{seen['max_drawdown'] * 100:.2f} %"
    add("drawdown", "Result", "Largest fall of the account between finished trades", drawdown)
    for row in seen["by_side"]:
        label = f"{row['side'].capitalize()} trades"
        text = f"{row['trades']}, of them {row['won']} with a gain; net {row['net']:.2f} {unit}"
        add(f"side_{row['side'].lower()}", "By side", label, text)
    for n, row in enumerate(seen["by_exit"], 1):
        label = f"Ended because: {_end_words(row['reason'])}"
        text = f"{row['trades']}, of them {row['won']} with a gain; net {row['net']:.2f} {unit}"
        add(f"exit_{n}", "By reason", label, text)
    for t in trades[-REVIEWED:]:
        kept = [f for f in t.entry_features if f["id"] in ("delta", "volume_rank", "book_10")]
        known = "; ".join(f"{f['label']}: {f['value']}" for f in kept if f["value"] is not None)
        text = (
            f"{t.side.lower()}, in at {clock(t.entry_ms)}, out at {clock(t.exit_ms)}, "
            f"net {t.net:.2f} {unit}, best {t.best:.2f}, worst {t.worst:.2f}, "
            f"{_end_words(t.exit_reason)}"
        )
        add(f"trade_{t.seq}", "Trades", f"Trade {t.seq}", f"{text}. {known}" if known else text)
    return out


@router.post("/{run_id}/review")
async def review_run(
    run_id: str,
    body: ReviewIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sends the report and the last trades to the user's own AI provider. Nothing is stored."""

    def work() -> dict[str, Any]:
        run = _own(db, user, run_id)
        trades = runs.trades_of(db, run.id)
        if not trades:
            raise NotReadable("There is no finished trade to review yet.")
        head = _head(db, [run])[0]
        about = {
            "source": f"{run.contract['symbol']} perpetual, "
            f"{'made-up test data' if run.contract['simulated'] else 'public market data'}. "
            "It is not spot XAUUSD.",
            "run": f"{'a backtest on recorded data' if run.kind == 'backtest' else 'a paper run'} "
            f"of {head['strategy']['name']} version {head['strategy']['version']}",
        }
        facts = review_facts(run, trades)
        question = body.question.strip() or REVIEW_QUESTION
        answer = analyse(db, user, facts=facts, about=about, question=question, system=REVIEW)
        return answer | {"facts": [vars(f) for f in facts], "data_source": about["source"]}

    return await run_in_threadpool(work)
