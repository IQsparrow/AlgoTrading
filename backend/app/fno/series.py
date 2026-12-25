"""Load a futures series for backtest and paper. Specific contracts and the continuous stitch
share this."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc, to_ist
from app.data.provision import ensure_market_data
from app.db.models import Candle, Instrument
from app.fno.catalog import upsert_synthetic_contracts
from app.fno.continuous import RawQuote, build_continuous, to_sim_inputs
from app.fno.real_contracts import is_real_fno
from app.fno.synthetic import ContractSpec
from app.fno.underlyings import resolve_underlying
from app.strategies.engine import Bar


@dataclass(frozen=True)
class LoadedSeries:
    bars: list[Bar]
    quotes: dict[datetime, RawQuote] | None
    rows: list[Candle]
    underlying: str
    segment: str


def _rows(db: Session, instrument_id: str, timeframe: str, to_ts: datetime) -> list[Candle]:
    return list(
        db.scalars(
            select(Candle)
            .where(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == timeframe,
                Candle.ts_utc <= as_utc(to_ts),
            )
            .order_by(Candle.ts_utc.asc())
        ).all()
    )


def _bars(rows: list[Candle]) -> list[Bar]:
    return [
        Bar(
            ts=as_utc(r.ts_utc), open=r.open, high=r.high, low=r.low, close=r.close, volume=r.volume
        )
        for r in rows
    ]


def _spec(instrument: Instrument) -> ContractSpec:
    if instrument.expiry_date is None or not instrument.underlying_symbol:
        raise ValueError(f"{instrument.symbol} is not a futures contract")
    return ContractSpec(
        symbol=instrument.symbol,
        underlying=instrument.underlying_symbol,
        expiry=instrument.expiry_date,
        series="monthly" if "-FUT-M-" in instrument.symbol else "weekly",
        lot_size=instrument.lot_size,
        tick_size=instrument.tick_size,
    )


def load_specific(
    db: Session, instrument: Instrument, timeframe: str, to_ts: datetime, now: datetime
) -> LoadedSeries:
    ensure_market_data(db, instrument, now)
    rows = _rows(db, instrument.id, timeframe, to_ts)
    return LoadedSeries(
        bars=_bars(rows),
        quotes=None,
        rows=rows,
        underlying=instrument.underlying_symbol or "",
        segment=instrument.segment,
    )


def load_continuous(
    db: Session,
    instrument: Instrument,
    timeframe: str,
    to_ts: datetime,
    now: datetime,
) -> LoadedSeries:
    underlying = resolve_underlying(db, instrument.underlying_symbol or instrument.symbol)
    if underlying is None:
        raise ValueError(f"no futures underlying for {instrument.symbol}")
    upsert_synthetic_contracts(db, to_ist(now).date())
    listed = list(
        db.scalars(
            select(Instrument).where(
                Instrument.underlying_symbol == underlying,
                Instrument.segment == "FUT",
                Instrument.active.is_(True),
            )
            # A fixed order: the bars are fingerprinted in it, and an unordered read can change
            # between two identical runs.
            .order_by(Instrument.expiry_date, Instrument.symbol)
        ).all()
    )
    # One source per series: real contracts replace synthetic ones for this underlying (D63).
    real = [row for row in listed if is_real_fno(row)]
    contracts = real or [row for row in listed if not is_real_fno(row)]
    specs = [_spec(row) for row in contracts if row.expiry_date is not None]
    bars_by: dict[str, list[Bar]] = {}
    rows: list[Candle] = []
    id_by_symbol = {row.symbol: row.id for row in contracts}
    for row in contracts:
        if row.expiry_date is None:
            continue
        ensure_market_data(db, row, now)
        contract_rows = _rows(db, row.id, timeframe, to_ts)
        rows.extend(contract_rows)
        bars_by[row.symbol] = _bars(contract_rows)
    if real and not any(bars_by.values()):
        raise ValueError(
            f"no real bars at {timeframe} for {underlying}; synthetic series not used (D63)"
        )
    series = build_continuous(specs, bars_by)
    bars, quotes = to_sim_inputs(series)
    quotes = {
        ts: replace(q, instrument_id=id_by_symbol.get(q.contract_id, q.instrument_id))
        for ts, q in quotes.items()
    }
    return LoadedSeries(bars=bars, quotes=quotes, rows=rows, underlying=underlying, segment="FUT")
