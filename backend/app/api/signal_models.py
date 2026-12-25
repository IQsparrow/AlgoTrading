"""Built-in signal models on the Indian chart: GET /models/trendline-breaker.

The same Trendline Breaker model the MT5 chart uses (app/strategies/trendline_breaker.py), run on
the stored bars of an instrument. Chart overlay only: it places no order and no paper trade.
Nothing after `to` is read, so a replay cursor never sees a later bar.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.api.candles import check_chart_timeframe
from app.api.deps import get_current_user
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.data.chart_timeframes import load_chart_rows
from app.data.provision import ensure_market_data
from app.db.base import get_db
from app.db.models import Instrument, User
from app.fx.pairs import is_fx
from app.mt5 import tlb

router = APIRouter(prefix="/models", tags=["market-data"])


def price_digits(tick: Decimal) -> int:
    """Decimal places of the tick size: 0.05 gives 2."""
    return max(0, -int(tick.normalize().as_tuple().exponent))


@router.get("/trendline-breaker")
def trendline_breaker_overlay(
    instrument_id: str = Query(max_length=64),
    timeframe: str = Query(max_length=8),
    to: AwareDatetime | None = None,
    from_: AwareDatetime | None = Query(None, alias="from"),
    bars: int = Query(tlb.OVERLAY_BARS, ge=1, le=tlb.OVERLAY_BARS_MAX),
    swing_length: int = Query(5, ge=1, le=100),
    retest_bars: int = Query(20, ge=1, le=1000),
    direction: str = Query("both", max_length=5),
    stop_buffer_ticks: int = Query(0, ge=0, le=100_000),
    risk_reward: str = Query("2", max_length=12),
    max_bars_in_trade: int = Query(0, ge=0, le=100_000),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    check_chart_timeframe(timeframe, is_fx(instrument))
    if instrument.tick_size <= 0:
        raise ValidationError(
            "this instrument has no tick size, so the stop buffer cannot be worked out",
            details={"instrument_id": instrument_id},
        )
    params = tlb.params_from(
        {
            "swing_length": swing_length,
            "retest_bars": retest_bars,
            "direction": direction,
            "stop_buffer_ticks": stop_buffer_ticks,
            "risk_reward": risk_reward,
            "max_bars_in_trade": max_bars_in_trade,
        }
    )
    tlb.check_range(from_, to)
    ensure_market_data(db, instrument, now_utc())
    end = as_utc(to) if to is not None else None
    rows = load_chart_rows(db, instrument_id, timeframe, start=None, end=end, limit=bars)
    return tlb.overlay_doc(
        tlb.plain_bars(rows),
        instrument.tick_size,
        price_digits(instrument.tick_size),
        params,
        symbol=instrument.symbol,
        timeframe=timeframe,
        price="last",
        start=from_,
    )
