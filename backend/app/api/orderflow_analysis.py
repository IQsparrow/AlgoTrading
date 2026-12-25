"""The AI analyst (docs/orderflow/API_DESIGN.md): the figures it reads, and its checked answer.

The figures cost nothing. Only a question sends anything to the AI provider, and only this table
goes there. Nothing is stored, and nothing here can place an order.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.ai.orderflow_analysis import MAX_QUESTION_CHARS, analyse
from app.api.deps import get_current_user
from app.api.orderflow_feed import live_data
from app.api.orderflow_replay import engine_of
from app.api.orderflow_strategy import gather, mine
from app.db.base import get_db
from app.db.models import User
from app.orderflow import rules, summary
from app.orderflow.collector import Collector, iso
from app.orderflow.summary import BARS, Fact, NotReadable
from app.orderflow.types import InstrumentSpec
from app.strategies.dsl import StrategyDSL

router = APIRouter(prefix="/orderflow", tags=["orderflow analysis"])

Timeframe = Literal["1m", "5m", "15m", "60m"]
STRATEGY_BARS = 60


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timeframe: Timeframe = "5m"
    version_id: str | None = Field(default=None, max_length=64)
    question: str = Field(default="", max_length=MAX_QUESTION_CHARS)


def _source_words(spec: InstrumentSpec, mode: str) -> str:
    kind = "made-up test data, not a market" if spec.simulated else "public market data"
    when = "a replay of a recorded day" if mode == "REPLAY" else "the live feed"
    return (
        f"{spec.symbol}, a {spec.base_asset} perpetual in {spec.quote_asset} on {spec.venue}: "
        f"{kind}, from {when}. It is not spot XAUUSD."
    )


async def _table(
    source: Collector,
    about: dict[str, Any],
    db: Session,
    user: User,
    timeframe: Timeframe,
    version_id: str | None,
    stored: bool,
) -> dict[str, Any]:
    if not about["usable"]:
        why = about["reason"] or "the order book is not proven at the moment"
        raise NotReadable(f"The data cannot be trusted now, so there is no reading: {why}")
    store = db if stored else None
    facts, _, end = await gather(source, summary.document(timeframe), BARS, store)
    found: list[Fact] = await run_in_threadpool(summary.build, facts, timeframe, end)
    strategy: dict[str, Any] | None = None
    if version_id is not None:
        chosen = await run_in_threadpool(mine, db, user, version_id)
        found += await _rules(source, chosen.dsl, store)
        strategy = {"version_id": version_id, "version": chosen.version, "name": chosen.name}
    by_id = {f.id: f for f in found}
    return {
        **about,
        "timeframe": timeframe,
        "as_of": iso(end),
        "strategy": strategy,
        "data_source": _source_words(facts.spec, about["mode"]),
        "data_quality": [
            f"{by_id[id_].label}: {by_id[id_].value}"
            for id_ in ("data_trades", "data_book", "data_day")
        ],
        "facts": found,
        "end_ms": end,
    }


async def _rules(source: Collector, dsl: StrategyDSL, db: Session | None) -> list[Fact]:
    facts, first, end = await gather(source, dsl, STRATEGY_BARS, db)

    def work() -> list[Fact]:
        return summary.strategy_facts(dsl, rules.evaluate(dsl, facts, first, end))

    return await run_in_threadpool(work)


def _view(table: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in table.items() if k != "end_ms"} | {
        "facts": [asdict(f) for f in table["facts"]]
    }


async def _ask(table: dict[str, Any], db: Session, user: User, body: Question) -> dict[str, Any]:
    about = {
        "source": table["data_source"],
        "bars": f"the last {BARS} bars of {table['timeframe']}, up to "
        f"{summary.clock(table['end_ms'])} IST",
    }
    result = await run_in_threadpool(
        lambda: analyse(db, user, facts=table["facts"], about=about, question=body.question)
    )
    return _view(table) | result


@router.get("/instruments/{instrument_id}/analysis")
async def read_figures(
    instrument_id: str,
    timeframe: Timeframe = "5m",
    version_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The table the AI would get now. No AI is called."""
    source, about = live_data(instrument_id)
    return _view(await _table(source, about, db, user, timeframe, version_id, stored=True))


@router.get("/replays/{replay_id}/analysis")
async def read_replay_figures(
    replay_id: str,
    timeframe: Timeframe = "5m",
    version_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    source, about = engine_of(user, replay_id)
    return _view(await _table(source, about, db, user, timeframe, version_id, stored=False))


@router.post("/instruments/{instrument_id}/analysis")
async def ask(
    instrument_id: str,
    body: Question,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Sends the table and the question to the user's own AI provider. Data that is stale or not
    proven is refused before that, so it costs nothing."""
    source, about = live_data(instrument_id)
    table = await _table(source, about, db, user, body.timeframe, body.version_id, stored=True)
    return await _ask(table, db, user, body)


@router.post("/replays/{replay_id}/analysis")
async def ask_in_replay(
    replay_id: str,
    body: Question,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    source, about = engine_of(user, replay_id)
    table = await _table(source, about, db, user, body.timeframe, body.version_id, stored=False)
    return await _ask(table, db, user, body)
