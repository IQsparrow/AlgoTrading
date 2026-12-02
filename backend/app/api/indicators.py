"""Indicator API (docs/05): GET /indicators.

Values come from bars at or before `to` only, so a replay cursor never sees future bars.
Series rows are [ts_utc_iso, value_string | null]; `null` marks warm-up bars.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.errors import NotFoundError, ValidationError
from app.core.money import price
from app.core.time import as_utc, now_utc, to_ist
from app.data.provision import ensure_market_data
from app.data.timeframes import Timeframe
from app.db.base import get_db
from app.db.models import Candle, Instrument, User
from app.indicators.registry import MAX_PERIOD, OhlcvSeries, compute, normalize_params

router = APIRouter(prefix="/indicators", tags=["market-data"])

IndicatorName = Literal["EMA", "SMA", "RSI", "MACD", "ATR", "VWAP", "BBANDS", "STOCH", "SUPERTREND"]
DEFAULT_LIMIT = 2000
MAX_LIMIT = 10000

PositiveInt = Annotated[int | None, Query(ge=1, le=MAX_PERIOD)]


@router.get("")
def get_indicator(
    instrument_id: str,
    timeframe: Timeframe,
    name: IndicatorName,
    period: PositiveInt = None,
    fast: PositiveInt = None,
    slow: PositiveInt = None,
    signal: PositiveInt = None,
    mult: PositiveInt = None,
    smooth: PositiveInt = None,
    to: AwareDatetime | None = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    ensure_market_data(db, instrument, now_utc())

    params = checked_params(
        name,
        {
            "period": period,
            "fast": fast,
            "slow": slow,
            "signal": signal,
            "mult": mult,
            "smooth": smooth,
        },
    )

    stmt = select(Candle).where(
        Candle.instrument_id == instrument_id,
        Candle.timeframe == timeframe,
    )
    if to is not None:
        stmt = stmt.where(Candle.ts_utc <= as_utc(to))
    rows = list(reversed(db.scalars(stmt.order_by(Candle.ts_utc.desc()).limit(limit)).all()))

    return series_payload(name, timeframe, params, rows)


def checked_params(name: str, supplied: dict[str, int | None]) -> dict[str, int]:
    try:
        return normalize_params(name, {k: v for k, v in supplied.items() if v is not None})
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc


def series_payload(
    name: str, timeframe: str, params: dict[str, int], rows: list[Candle]
) -> dict[str, Any]:
    """The indicator over these bars (ascending). Shared with the MT5 route (docs/29)."""
    times = [as_utc(r.ts_utc) for r in rows]
    data = OhlcvSeries(
        high=[r.high for r in rows],
        low=[r.low for r in rows],
        close=[r.close for r in rows],
        volume=[r.volume for r in rows],
        sessions=[to_ist(t).date() for t in times],
    )
    columns = compute(name, params, data)
    return {
        "name": name,
        "timeframe": timeframe,
        "params": params,
        "series": {
            key: [
                [t.isoformat(), None if v is None else str(price(v))]
                for t, v in zip(times, column, strict=False)
            ]
            for key, column in columns.items()
        },
    }
