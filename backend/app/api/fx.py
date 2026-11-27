"""Forex API (docs/17, simulation only): pairs, market hours, the size and cost calculators.

Everything here is GLOBAL-SIM: no broker, no orders. Candles for a pair come from the normal
candle routes; a pair's rows carry the spread as one more value.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.fx import FX_BADGE, service
from app.fx import sessions as fx_sessions
from app.fx.costs import DEFAULT_MODEL, FxCostModel
from app.fx.data import FX_SOURCES
from app.fx.pairs import ensure_pairs, get_pair, list_pairs, to_public

router = APIRouter(prefix="/fx", tags=["forex"])
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
# Money and sizes travel as strings, never floats.
Number = Annotated[str, Field(pattern=r"^-?\d+(\.\d+)?$", max_length=32)]


class SizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_id: str
    equity: Number
    risk_percent: Number
    stop_pips: Number
    account_currency: Currency
    max_lots: Number | None = None
    leverage: Number | None = None


class CostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    instrument_id: str
    side: Literal["BUY", "SELL"]
    lots: Number
    entry_ts: AwareDatetime
    exit_ts: AwareDatetime
    account_currency: Currency
    model: dict[str, Any] = Field(default_factory=dict)


@router.get("/pairs")
def pairs(_: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {
        "badge": FX_BADGE,
        "data_sources": list(FX_SOURCES),
        "items": [to_public(i, p) for i, p in list_pairs(db)],
    }


@router.post("/pairs/seed")
def seed_pairs(_: User = Depends(require_owner), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create the default pairs that are missing. Safe to repeat."""
    return {"created": ensure_pairs(db), "items": [to_public(i, p) for i, p in list_pairs(db)]}


@router.get("/pairs/{instrument_id}")
def pair(
    instrument_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return to_public(*get_pair(db, instrument_id))


@router.delete("/pairs/{instrument_id}/bars")
def clear_pair_bars(
    instrument_id: str, _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Remove a pair's bars so a different data source can be loaded (sources are not mixed)."""
    return {"removed": service.clear_bars(db, instrument_id)}


@router.get("/market")
def market(_: User = Depends(get_current_user)) -> dict[str, Any]:
    now = now_utc()
    is_open = fx_sessions.is_open(now)
    change = fx_sessions.next_change(now).isoformat()
    return {
        "badge": FX_BADGE,
        "as_of": now.isoformat(),
        "is_open": is_open,
        "trading_day": fx_sessions.trading_day(now).isoformat(),
        "sessions": fx_sessions.active_sessions(now),
        "closes_at": change if is_open else None,
        "opens_at": None if is_open else change,
        "hours": "Sunday 17:00 to Friday 17:00 New York time",
    }


@router.get("/cost-model")
def cost_model(_: User = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "model": DEFAULT_MODEL.to_dict(),
        "model_hash": DEFAULT_MODEL.version_hash(),
        "fields": {
            "spread_pips": "Fixed spread for every fill. Empty: the bar's stored spread.",
            "slippage_pips": "Added against you on every fill.",
            "commission_per_lot": "Per side, per standard lot, in commission_currency.",
            "swap_long_pips": "Per night held long. Negative is a charge.",
            "swap_short_pips": "Per night held short. Negative is a charge.",
            "max_spread_pips": "A fill is refused when the spread is above this.",
        },
        "notes": "Simulation defaults, not a broker's prices. Wednesday's rollover is 3 nights.",
    }


@router.post("/position-size")
def position_size(
    body: SizeRequest, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.size_position(db, now_utc(), **body.model_dump())


@router.post("/estimate-costs")
def estimate_costs(
    body: CostRequest, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.estimate_costs(
        db,
        now_utc(),
        instrument_id=body.instrument_id,
        side=body.side,
        lots=body.lots,
        entry_ts=body.entry_ts,
        exit_ts=body.exit_ts,
        account_currency=body.account_currency,
        model=FxCostModel.from_dict(body.model),
    )
