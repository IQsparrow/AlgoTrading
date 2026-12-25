"""Backtest API (docs/05 Backtesting). Runs are synchronous in M5; reads are scoped to the owner
(404 otherwise)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.backtest.service import BacktestParams, run_backtest
from app.core.errors import NotFoundError
from app.core.time import as_utc
from app.data.broker_history import bar_source
from app.db.base import get_db
from app.db.models import BacktestMetric, BacktestRun, BacktestTrade, User

router = APIRouter(tags=["backtests"])


class BacktestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy_version_id: str
    instrument_id: str
    from_ts: AwareDatetime
    to_ts: AwareDatetime
    # Strings, not numbers: money and bps must never pass through float.
    initial_capital: str = Field(default="100000", pattern=r"^\d{1,15}(\.\d{1,2})?$")
    slippage_bps: str = Field(default="5", pattern=r"^\d{1,3}(\.\d{1,4})?$")
    cost_model: str = "in_equity_intraday_v1"
    contract_mode: str = "specific"
    lots: int | None = Field(default=None, ge=1, le=100000)
    # Forex pairs only: {account_currency, leverage, max_lots, flatten_before_weekend,
    # stop_out_level, cost_model:{...}}. Numbers as strings.
    fx: dict[str, Any] | None = None


def _run_out(db: Session, run: BacktestRun) -> dict[str, Any]:
    snapshot = run.data_snapshot_json
    # Stored before runs recorded it: read the series as it is now.
    if not snapshot.get("bar_source"):
        source = bar_source(db, {run.instrument_id}, run.timeframe, "")
        snapshot = {**snapshot, "bar_source": source} if source else snapshot
    return {
        "id": run.id,
        "strategy_version_id": run.strategy_version_id,
        "instrument_id": run.instrument_id,
        "timeframe": run.timeframe,
        "from_ts": as_utc(run.from_ts).isoformat(),
        "to_ts": as_utc(run.to_ts).isoformat(),
        "status": run.status,
        "cost_model": run.cost_model_json,
        "config": run.config_json,
        "data_snapshot": snapshot,
        "result_sha256": run.result_sha256,
        # Option runs: {"source": "MODEL" | "REAL", "label", ...}; null for every other run (D108).
        "premium_source": run.premium_source_json,
        "metrics": run.report_json["metrics"],
        "costs_itemized": run.report_json["costs_itemized"],
        "created_at": as_utc(run.created_at).isoformat(),
        "finished_at": as_utc(run.finished_at).isoformat(),
    }


def _owned_run(db: Session, user: User, run_id: str) -> BacktestRun:
    run = db.get(BacktestRun, run_id)
    if run is None or run.user_id != user.id:
        raise NotFoundError("backtest run not found", details={"run_id": run_id})
    return run


@router.post("/backtests")
def create_backtest(
    body: BacktestCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = run_backtest(
        db,
        user,
        BacktestParams(
            strategy_version_id=body.strategy_version_id,
            instrument_id=body.instrument_id,
            from_ts=body.from_ts,
            to_ts=body.to_ts,
            initial_capital=Decimal(body.initial_capital),
            slippage_bps=Decimal(body.slippage_bps),
            cost_model_id=body.cost_model,
            contract_mode=body.contract_mode,
            lots=body.lots,
            fx=body.fx,
        ),
    )
    return _run_out(db, run)


@router.get("/backtests")
def list_backtests(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(BacktestRun)
        .where(BacktestRun.user_id == user.id)
        .order_by(BacktestRun.created_at.desc())
    ).all()
    return [_run_out(db, r) for r in rows]


@router.get("/backtests/{run_id}")
def get_backtest(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return _run_out(db, _owned_run(db, user, run_id))


@router.get("/backtests/{run_id}/trades")
def get_trades(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    run = _owned_run(db, user, run_id)
    rows = db.scalars(
        select(BacktestTrade).where(BacktestTrade.run_id == run.id).order_by(BacktestTrade.seq)
    ).all()
    return [
        {
            "seq": t.seq,
            "side": t.side,
            "qty": t.qty,
            "entry_ts": as_utc(t.entry_ts).isoformat(),
            "entry_price": str(t.entry_price),
            "exit_ts": as_utc(t.exit_ts).isoformat(),
            "exit_price": str(t.exit_price),
            "exit_reason": t.exit_reason,
            "gross_pnl": str(t.gross_pnl),
            "costs": str(t.costs),
            "pnl": str(t.pnl),
            "mae": str(t.mae),
            "mfe": str(t.mfe),
            "margin": None if not t.costs_json else t.costs_json.get("margin"),
            "costs_json": t.costs_json,
        }
        for t in rows
    ]


@router.get("/backtests/{run_id}/metrics")
def get_metrics(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    run = _owned_run(db, user, run_id)
    metric = db.scalar(select(BacktestMetric).where(BacktestMetric.run_id == run.id))
    if metric is None:
        raise NotFoundError("backtest metrics not found", details={"run_id": run_id})
    return metric.metrics_json


@router.get("/backtests/{run_id}/report")
def get_report(
    run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    run = _owned_run(db, user, run_id)
    return {
        "run_id": run.id,
        "result_sha256": run.result_sha256,
        "premium_source": run.premium_source_json,
        **run.report_json,
    }
