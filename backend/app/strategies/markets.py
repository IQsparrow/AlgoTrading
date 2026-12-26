"""Which side of the app a strategy belongs to: India, Forex or both.

The Forex side has no options, futures or stocks and the Indian side has no currency pairs, so a
list on one side leaves out what the other side made. Nothing is stored: the answer comes from the
rules first, then from where the strategy has been run. This only sorts lists. The engines keep
their own refusals (`refuse_backtest_only`, `refuse_fx_only_rules`, ...) and never read it.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any, Literal

import pydantic
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    BacktestRun,
    Instrument,
    Mt5Deployment,
    OfRun,
    PaperDeployment,
    Strategy,
    StrategyVersion,
)
from app.fx import FX_EXCHANGE
from app.mt5 import MT5_EXCHANGE
from app.strategies.checks_v15 import backtest_only_features
from app.strategies.dsl import StrategyDSL
from app.strategies.orderflow import orderflow_conditions

Side = Literal["india", "forex"]
INDIA: Side = "india"
FOREX: Side = "forex"
BOTH: tuple[Side, ...] = (INDIA, FOREX)
NSE_OPEN, NSE_CLOSE = "09:15", "15:30"


def sides_of(raw: Any, run_on: Collection[Side] = ()) -> list[Side]:
    """`raw` is the newest saved document (None: nothing saved yet); `run_on` is where any version
    has been run. A strategy that nothing decides belongs to both sides."""
    try:
        dsl = StrategyDSL.model_validate(raw)
    except pydantic.ValidationError:
        return list(BOTH)
    if dsl.option is not None or backtest_only_features(dsl):
        return [INDIA]  # the Forex simulator and MT5 bots refuse these
    if dsl.context.market_sessions or dsl.signal_model is not None or orderflow_conditions(dsl):
        return [FOREX]  # the Indian backtest and paper trading refuse these
    found = set(run_on)
    hours = dsl.context.session_filter
    if hours is not None and hours.start >= NSE_OPEN and hours.end <= NSE_CLOSE:
        found.add(INDIA)
    return [side for side in BOTH if side in found] or list(BOTH)


def _run_on(db: Session, ids: Sequence[str]) -> dict[str, set[Side]]:
    """The sides each strategy has been backtested, deployed or paper traded on."""
    found: dict[str, set[Side]] = {}
    tested = (
        select(StrategyVersion.strategy_id, Instrument.exchange)
        .join(BacktestRun, BacktestRun.strategy_version_id == StrategyVersion.id)
        .join(Instrument, Instrument.id == BacktestRun.instrument_id)
        .where(StrategyVersion.strategy_id.in_(ids))
        .distinct()
    )
    for strategy_id, exchange in db.execute(tested):
        side = FOREX if exchange in (FX_EXCHANGE, MT5_EXCHANGE) else INDIA
        found.setdefault(strategy_id, set()).add(side)
    used: tuple[tuple[Any, Side], ...] = (
        (PaperDeployment, INDIA),
        (Mt5Deployment, FOREX),
        (OfRun, FOREX),
    )
    for model, side in used:
        rows = db.scalars(
            select(StrategyVersion.strategy_id)
            .join(model, model.strategy_version_id == StrategyVersion.id)
            .where(StrategyVersion.strategy_id.in_(ids))
            .distinct()
        )
        for strategy_id in rows:
            found.setdefault(strategy_id, set()).add(side)
    return found


def sides_of_strategies(db: Session, strategies: Sequence[Strategy]) -> dict[str, list[Side]]:
    ids = [s.id for s in strategies]
    if not ids:
        return {}
    newest = (
        select(StrategyVersion.strategy_id, func.max(StrategyVersion.version_int).label("n"))
        .where(StrategyVersion.strategy_id.in_(ids))
        .group_by(StrategyVersion.strategy_id)
        .subquery()
    )
    rows = db.execute(
        select(StrategyVersion.strategy_id, StrategyVersion.dsl_json).join(
            newest,
            (newest.c.strategy_id == StrategyVersion.strategy_id)
            & (newest.c.n == StrategyVersion.version_int),
        )
    )
    documents = {strategy_id: raw for strategy_id, raw in rows}
    run_on = _run_on(db, ids)
    return {i: sides_of(documents.get(i), run_on.get(i, ())) for i in ids}
