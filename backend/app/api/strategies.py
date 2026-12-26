"""Strategy API (docs/05 Strategies, docs/16 replay markers).

Versions are immutable: there is no update route. A save always validates the DSL first and stores
the normalized, validated document. Signals are computed from the first stored bar up to `to`, so
markers never change as the replay cursor moves (no look-ahead, stable warm-up).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.data.provision import ensure_market_data
from app.db.base import get_db
from app.db.models import Candle, Instrument, Strategy, StrategyVersion, User
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, evaluate
from app.strategies.markets import BOTH, Side, sides_of, sides_of_strategies
from app.strategies.orderflow import refuse_orderflow
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl

router = APIRouter(tags=["strategies"])


class VersionConflict(AppError):
    code = "VERSION_CONFLICT"
    http_status = 409


class StrategyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)


class DslBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dsl_json: dict[str, Any]


def _strategy_out(strategy: Strategy, markets: Sequence[Side] = BOTH) -> dict[str, Any]:
    return {
        "id": strategy.id,
        "name": strategy.name,
        "description": strategy.description,
        "markets": list(markets),
        "created_at": as_utc(strategy.created_at).isoformat(),
    }


def _version_out(version: StrategyVersion) -> dict[str, Any]:
    return {
        "id": version.id,
        "strategy_id": version.strategy_id,
        "version_int": version.version_int,
        "dsl_schema_version": version.dsl_schema_version,
        "validated": version.validated,
        "created_at": as_utc(version.created_at).isoformat(),
        "dsl_json": version.dsl_json,
    }


def _owned_strategy(db: Session, user: User, strategy_id: str) -> Strategy:
    strategy = db.get(Strategy, strategy_id)
    if strategy is None or strategy.user_id != user.id:
        raise NotFoundError("strategy not found", details={"strategy_id": strategy_id})
    return strategy


def _version(db: Session, strategy: Strategy, version_int: int) -> StrategyVersion:
    version = db.scalar(
        select(StrategyVersion).where(
            StrategyVersion.strategy_id == strategy.id,
            StrategyVersion.version_int == version_int,
        )
    )
    if version is None:
        raise NotFoundError("strategy version not found", details={"version_int": version_int})
    return version


@router.get("/strategy-templates")
def get_templates(_: User = Depends(get_current_user)) -> list[dict[str, Any]]:
    return [{**t, "markets": sides_of(t["dsl_json"])} for t in list_templates()]


@router.post("/strategies/validate")
def validate_strategy(body: DslBody, _: User = Depends(get_current_user)) -> dict[str, Any]:
    return validate_dsl(body.dsl_json).to_dict()


@router.get("/strategies")
def list_strategies(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Strategy).where(Strategy.user_id == user.id).order_by(Strategy.created_at)
    ).all()
    markets = sides_of_strategies(db, rows)
    return [_strategy_out(s, markets[s.id]) for s in rows]


@router.post("/strategies")
def create_strategy(
    body: StrategyCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    strategy = Strategy(user_id=user.id, name=body.name.strip(), description=body.description)
    db.add(strategy)
    db.commit()
    db.refresh(strategy)
    return _strategy_out(strategy)


@router.post("/strategies/{strategy_id}/versions")
def create_version(
    strategy_id: str,
    body: DslBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    strategy = _owned_strategy(db, user, strategy_id)
    result = validate_dsl(body.dsl_json)
    if not result.valid or result.dsl is None:
        raise ValidationError(
            "strategy DSL is invalid", details={"errors": result.to_dict()["errors"]}
        )
    last = db.scalar(
        select(func.max(StrategyVersion.version_int)).where(
            StrategyVersion.strategy_id == strategy.id
        )
    )
    version = StrategyVersion(
        strategy_id=strategy.id,
        version_int=(last or 0) + 1,
        dsl_json=result.dsl.model_dump(mode="json"),
        dsl_schema_version=result.dsl.dsl_schema_version,
        validated=True,
    )
    db.add(version)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise VersionConflict("version number was taken by a concurrent save; retry") from exc
    db.refresh(version)
    return _version_out(version)


@router.get("/strategies/{strategy_id}/versions")
def list_versions(
    strategy_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    strategy = _owned_strategy(db, user, strategy_id)
    rows = db.scalars(
        select(StrategyVersion)
        .where(StrategyVersion.strategy_id == strategy.id)
        .order_by(StrategyVersion.version_int)
    ).all()
    return [_version_out(v) for v in rows]


@router.get("/strategies/{strategy_id}/versions/{version_int}")
def get_version(
    strategy_id: str,
    version_int: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    strategy = _owned_strategy(db, user, strategy_id)
    return _version_out(_version(db, strategy, version_int))


@router.get("/strategies/{strategy_id}/versions/{version_int}/signals")
def get_signals(
    strategy_id: str,
    version_int: int,
    instrument_id: str,
    to: AwareDatetime | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    strategy = _owned_strategy(db, user, strategy_id)
    version = _version(db, strategy, version_int)
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_orderflow(dsl, "this chart")
    timeframe = dsl.context.timeframe
    ensure_market_data(db, instrument, now_utc())

    stmt = select(Candle).where(
        Candle.instrument_id == instrument.id, Candle.timeframe == timeframe
    )
    if to is not None:
        stmt = stmt.where(Candle.ts_utc <= as_utc(to))
    rows = db.scalars(stmt.order_by(Candle.ts_utc.asc())).all()
    bars = [
        Bar(
            ts=as_utc(r.ts_utc),
            open=r.open,
            high=r.high,
            low=r.low,
            close=r.close,
            volume=r.volume,
        )
        for r in rows
    ]
    signals = evaluate(dsl, bars)
    return {
        "instrument_id": instrument.id,
        "timeframe": timeframe,
        "to": None if to is None else as_utc(to).isoformat(),
        "signals": [{"ts": s.ts.isoformat(), "type": s.type, "reason": s.reason} for s in signals],
    }
