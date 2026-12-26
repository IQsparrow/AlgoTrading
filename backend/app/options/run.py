"""Build an option pricer and the underlying bars a backtest or paper step needs.

Premiums use the synthetic underlying keyed by the resolved symbol (the same walk as synthetic
futures), not a second random walk. The index chart symbol "NIFTY 50" resolves to NIFTY. Synthetic
data exists for the offline sample underlyings only (D119); any other underlying prices from its
real contracts or is refused.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import cast

from sqlalchemy.orm import Session

from app.core.time import as_utc, now_utc, to_ist
from app.data.synthetic import SyntheticAdapter, build_history
from app.db.models import Candle, Instrument
from app.fno.underlyings import (
    require_sample_for_synthetic,
    resolve_underlying,
    underlying_strike_step,
)
from app.options.premium_breakout import side_selection, sides
from app.options.pricer import OptionPricer
from app.options.pricing import Right
from app.options.selection import OptionContract, Selection, option_symbol
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar


def underlying_key(db: Session, instrument: Instrument) -> str | None:
    return resolve_underlying(db, instrument.underlying_symbol or instrument.symbol)


def _step_for(db: Session, key: str) -> Decimal:
    step = underlying_strike_step(db, key)
    if step is None:
        raise ValueError(f"no strike step for {key}: the contract files list no options for it")
    return step


def pricer_for(
    db: Session, dsl: StrategyDSL, instrument: Instrument, contract_mode: str
) -> OptionPricer | None:
    """None when this run is not an option overlay. Raises ValueError on a bad option request."""
    if contract_mode == "continuous" and (
        dsl.option is not None or dsl.premium_breakout is not None or instrument.segment == "OPT"
    ):
        raise ValueError("options do not use the continuous futures series")
    if dsl.premium_breakout is not None:
        if instrument.segment in ("FUT", "OPT"):
            raise ValueError(
                "a premium breakout runs on the index or stock and picks the option itself; "
                "choose the underlying, not a contract"
            )
        key = underlying_key(db, instrument)
        if key is None:
            raise ValueError("a premium breakout needs a known underlying")
        spec = dsl.premium_breakout
        watched = sides(spec)
        return OptionPricer(
            key,
            selector=side_selection(spec, watched[0]),
            step=_step_for(db, key),
            rights=watched,
        )
    if dsl.option is not None:
        if instrument.segment == "FUT":
            raise ValueError("an option selector trades the underlying, not a futures contract")
        key = underlying_key(db, instrument)
        if key is None:
            raise ValueError("option selector needs a known underlying")
        return OptionPricer(
            key,
            selector=Selection(dsl.option.right, dsl.option.moneyness, dsl.option.expiry),
            step=_step_for(db, key),
        )
    if instrument.segment != "OPT":
        return None
    if instrument.strike is None or not instrument.option_type or instrument.expiry_date is None:
        raise ValueError("option instrument is missing strike, right, or expiry")
    key = resolve_underlying(db, instrument.underlying_symbol or "")
    if key is None:
        raise ValueError("option instrument has no underlying")
    right = instrument.option_type
    if right not in ("CE", "PE"):
        raise ValueError("option_type must be CE or PE")
    return OptionPricer(
        key,
        step=_step_for(db, key),
        pinned=OptionContract(
            underlying=key,
            right=cast(Right, right),  # checked to be CE or PE above
            strike=instrument.strike,
            expiry=instrument.expiry_date,
            symbol=instrument.symbol
            or option_symbol(key, instrument.expiry_date, right, instrument.strike),
        ),
    )


def spot_on_or_before(underlying: str, as_of: date, now: datetime | None = None) -> Decimal | None:
    """Last daily close on or before `as_of`. Bars after `as_of` are ignored."""
    history = build_history(underlying, now or now_utc())
    chosen: Decimal | None = None
    for bar in history["1d"]:
        if to_ist(bar.ts_utc).date() > as_of:
            break
        chosen = bar.close
    return chosen


def underlying_rows(
    db: Session, underlying: str, timeframe: str, to_ts: datetime, now: datetime
) -> list[Candle]:
    """Synthetic underlying bars up to `to_ts`. Not inserted. Same walk the chain uses. Refused for
    an underlying that is not an offline sample name: it has no synthetic series."""
    require_sample_for_synthetic(db, underlying)
    result = SyntheticAdapter(now).fetch(symbol=underlying, exchange="NSE", timeframe=timeframe)
    rows: list[Candle] = []
    end = as_utc(to_ts)
    for bar in result.bars:
        ts = as_utc(bar.ts_utc)
        if ts > end:
            continue
        rows.append(
            Candle(
                instrument_id="",
                timeframe=timeframe,
                ts_utc=ts,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
                quality_flags="",
            )
        )
    return rows


def bars_from_rows(rows: list[Candle]) -> list[Bar]:
    return [
        Bar(
            ts=as_utc(r.ts_utc), open=r.open, high=r.high, low=r.low, close=r.close, volume=r.volume
        )
        for r in rows
    ]
