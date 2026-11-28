"""Parameter sweep API (D108). Synchronous like a backtest; reads are scoped to the owner (404
otherwise). Registered before the backtest router so `/backtests/sweeps` is not read as a run id.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, StrictStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.backtests import BacktestCreate
from app.api.deps import get_current_user
from app.backtest.service import BacktestParams
from app.backtest.sweep import (
    MAX_COMBINATIONS,
    MAX_PARAMETERS,
    MAX_VALUES,
    RANK_METRICS,
    SweepParameter,
    SweepParams,
    run_sweep,
)
from app.core.errors import NotFoundError
from app.core.time import as_utc
from app.db.base import get_db
from app.db.models import BacktestSweep, User

router = APIRouter(tags=["backtests"])


class SweepParameterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=200)
    # Strings or whole numbers. A float is refused here, before it can reach a rule document.
    # The caps are enforced in the service so the refusal carries a plain message.
    values: list[StrictInt | StrictStr]


class SweepCreate(BacktestCreate):
    parameters: list[SweepParameterIn]
    rank_by: str = "net_return"
    split_ts: AwareDatetime | None = None
    split_percent: StrictInt | None = None


def _summary(sweep: BacktestSweep) -> dict[str, Any]:
    result = sweep.result_json
    return {
        "id": sweep.id,
        "strategy_version_id": sweep.strategy_version_id,
        "instrument_id": sweep.instrument_id,
        "symbol": result["symbol"],
        "timeframe": sweep.timeframe,
        "from_ts": as_utc(sweep.from_ts).isoformat(),
        "to_ts": as_utc(sweep.to_ts).isoformat(),
        "split_ts": as_utc(sweep.split_ts).isoformat(),
        "rank_by": sweep.rank_by,
        "combinations_tried": sweep.combinations,
        "combinations_refused": result["combinations_refused"],
        "best_in_sample": result["best_in_sample"],
        "warning_codes": [w["code"] for w in result["warnings"]],
        "result_sha256": sweep.result_sha256,
        "created_at": as_utc(sweep.created_at).isoformat(),
        "finished_at": as_utc(sweep.finished_at).isoformat(),
    }


def _out(sweep: BacktestSweep) -> dict[str, Any]:
    return {**_summary(sweep), **sweep.result_json}


@router.get("/backtests/sweeps/limits")
def sweep_limits(user: User = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "max_parameters": MAX_PARAMETERS,
        "max_values": MAX_VALUES,
        "max_combinations": MAX_COMBINATIONS,
        "rank_by": [
            {"metric": metric, "higher_is_better": higher}
            for metric, higher in RANK_METRICS.items()
        ],
    }


@router.post("/backtests/sweeps")
def create_sweep(
    body: SweepCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sweep = run_sweep(
        db,
        user,
        SweepParams(
            backtest=BacktestParams(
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
            parameters=tuple(SweepParameter(p.path, tuple(p.values)) for p in body.parameters),
            rank_by=body.rank_by,
            split_ts=body.split_ts,
            split_percent=body.split_percent,
        ),
    )
    return _out(sweep)


@router.get("/backtests/sweeps")
def list_sweeps(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(BacktestSweep)
        .where(BacktestSweep.user_id == user.id)
        .order_by(BacktestSweep.created_at.desc())
    ).all()
    return [_summary(r) for r in rows]


@router.get("/backtests/sweeps/{sweep_id}")
def get_sweep(
    sweep_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    sweep = db.get(BacktestSweep, sweep_id)
    if sweep is None or sweep.user_id != user.id:
        raise NotFoundError("sweep not found", details={"sweep_id": sweep_id})
    return _out(sweep)
