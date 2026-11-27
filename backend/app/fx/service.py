"""Forex queries that need the database: current rates, the size calculator, clearing a series."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import as_utc
from app.data.provision import ensure_market_data
from app.db.models import Candle, FxPair, Instrument, Order
from app.fx import costs, math
from app.fx.math import PairTerms
from app.fx.pairs import get_pair, list_pairs


def terms_of(instrument: Instrument, pair: FxPair) -> PairTerms:
    return PairTerms(
        symbol=instrument.symbol,
        base=pair.base_currency,
        quote=pair.quote_currency,
        pip_size=pair.pip_size,
        contract_size=pair.contract_size,
    )


def latest_bar(db: Session, instrument_id: str) -> Candle | None:
    return db.scalar(
        select(Candle)
        .where(Candle.instrument_id == instrument_id)
        .order_by(Candle.ts_utc.desc(), Candle.timeframe)
        .limit(1)
    )


def latest_rates(db: Session, now: datetime) -> dict[str, Decimal]:
    """Latest stored mid price of every pair, for currency conversion. A pair with no bars yet
    gets its synthetic history first, like a chart request would."""
    rates: dict[str, Decimal] = {}
    for instrument, _ in list_pairs(db):
        ensure_market_data(db, instrument, now)
        bar = latest_bar(db, instrument.id)
        if bar is not None:
            rates[instrument.symbol] = bar.close
    return rates


def _decimal(name: str, raw: str) -> Decimal:
    try:
        value = Decimal(raw)
    except ArithmeticError:
        raise ValidationError(f"{name} is not a number") from None
    if not value.is_finite():
        raise ValidationError(f"{name} is not a number")
    return value


def size_position(
    db: Session,
    now: datetime,
    *,
    instrument_id: str,
    equity: str,
    risk_percent: str,
    stop_pips: str,
    account_currency: str,
    max_lots: str | None,
    leverage: str | None,
) -> dict[str, Any]:
    instrument, pair = get_pair(db, instrument_id)
    terms = terms_of(instrument, pair)
    rates = latest_rates(db, now)
    result = math.position_size(
        terms,
        equity=_decimal("equity", equity),
        risk_fraction=_decimal("risk_percent", risk_percent) / 100,
        stop_pips=_decimal("stop_pips", stop_pips),
        account_ccy=account_currency,
        rates=rates,
        max_lots=None if max_lots is None else _decimal("max_lots", max_lots),
    )
    out: dict[str, Any] = {
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "account_currency": account_currency,
        "lots": str(result.lots),
        "units": str(result.units.normalize() if result.units else Decimal(0)),
        "stop_pips": str(result.stop_pips),
        "pip_value_per_lot": str(result.pip_value_per_lot),
        "risk_asked": str(result.risk_asked),
        "risk_amount": str(result.risk_amount),
        "too_small": result.lots == 0,
        "notional": str(math.notional(terms, result.lots, account_currency, rates)),
        "margin": None,
        "rates_used": {k: str(v) for k, v in sorted(rates.items())},
        "data_source": instrument.data_source,
    }
    if leverage is not None:
        out["margin"] = str(
            math.margin_required(
                terms, result.lots, _decimal("leverage", leverage), account_currency, rates
            )
        )
    return out


def estimate_costs(
    db: Session,
    now: datetime,
    *,
    instrument_id: str,
    side: str,
    lots: str,
    entry_ts: datetime,
    exit_ts: datetime,
    account_currency: str,
    model: costs.FxCostModel,
) -> dict[str, Any]:
    instrument, pair = get_pair(db, instrument_id)
    terms = terms_of(instrument, pair)
    size = _decimal("lots", lots)
    if size <= 0:
        raise ValidationError("lots must be more than 0")
    if as_utc(exit_ts) < as_utc(entry_ts):
        raise ValidationError("exit time must not be before entry time")
    spread = costs.spread_for(model, terms, None, pair.typical_spread_pips)
    result = costs.round_trip_costs(
        model,
        terms,
        side=side,
        lots=size,
        entry_spread=spread,
        exit_spread=spread,
        entry_ts=as_utc(entry_ts),
        exit_ts=as_utc(exit_ts),
        account_ccy=account_currency,
        rates=latest_rates(db, now),
    )
    return {
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "account_currency": account_currency,
        "spread_pips_used": format((spread / terms.pip_size).normalize(), "f"),
        "costs": result.to_dict(),
        "model": model.to_dict(),
        "model_hash": model.version_hash(),
    }


def clear_bars(db: Session, instrument_id: str) -> int:
    """Delete every bar of a pair so another source can be loaded. Refused once the pair has
    orders: their fills were priced from these bars."""
    instrument, _ = get_pair(db, instrument_id)
    used = db.scalar(select(func.count(Order.id)).where(Order.instrument_id == instrument.id))
    if int(used or 0) > 0:
        raise ValidationError("this pair has orders; its bars cannot be cleared")
    removed = db.scalar(
        select(func.count(Candle.id)).where(Candle.instrument_id == instrument.id)
    )
    db.execute(delete(Candle).where(Candle.instrument_id == instrument.id))
    instrument.data_source = ""
    db.commit()
    return int(removed or 0)
