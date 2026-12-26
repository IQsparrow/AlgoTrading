"""Real option premiums for a backtest (D108, closes D72).

An option backtest uses ONE premium source for the whole run, chosen here before the first bar:

- REAL: the signal bars are the stored candles of the live index (for example NIFTY-LIVE) and
  every fill and mark of the option leg is a stored candle of that real contract. Nothing is
  priced by the model in such a run. An entry whose contract has no candle at the fill bar is
  skipped, and a missing candle while a position is held refuses the run.
- MODEL: today's behaviour, the synthetic underlying and model premiums, with the reason real
  premiums were not used.

Real and model premiums are never mixed inside one run (D63).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc, to_ist
from app.db.models import Candle, Instrument
from app.fno.real_contracts import (
    REAL_LIVE_SOURCE,
    REAL_SOURCES,
    is_real_fno,
    real_contract_symbol,
)
from app.live.premium import LiveOptionPricer, PremiumBar
from app.options.pricer import OptionPricer

REAL: Final = "REAL"
MODEL: Final = "MODEL"
MODEL_LABEL: Final = (
    "Model premiums: priced from the synthetic underlying with a placeholder volatility. "
    "These are not exchange prices."
)
REAL_LABEL: Final = (
    "Real premiums: every fill and mark of the option uses a stored exchange candle of that "
    "contract, and the signals use the stored candles of the live index."
)
REAL_NOTE: Final = (
    "No model price is used in this run. An entry whose contract has no stored candle at the "
    "fill bar is skipped (listed under skipped as REAL_PREMIUM). A missing candle while a "
    "position is held refuses the run. Expiry settles at intrinsic value from the index close."
)


@dataclass(frozen=True)
class PremiumData:
    source: str
    label: dict[str, Any]
    rows: list[Candle] = field(default_factory=list)  # REAL only: the real index bars
    pricer: OptionPricer | None = None  # REAL only
    snapshot: dict[str, Any] = field(default_factory=dict)  # REAL only: goes into the report


def _model(reason: str) -> PremiumData:
    return PremiumData(
        source=MODEL,
        label={
            "source": MODEL,
            "label": MODEL_LABEL,
            "reason": f"Real premiums were not used: {reason}.",
        },
    )


def _candles(
    db: Session,
    instrument_ids: list[str],
    timeframe: str,
    to_ts: datetime,
    from_ts: datetime | None = None,
) -> list[Candle]:
    query = select(Candle).where(
        Candle.instrument_id.in_(instrument_ids),
        Candle.timeframe == timeframe,
        Candle.ts_utc <= as_utc(to_ts),
    )
    if from_ts is not None:
        query = query.where(Candle.ts_utc >= as_utc(from_ts))
    return list(db.scalars(query.order_by(Candle.ts_utc.asc(), Candle.instrument_id.asc())).all())


def _real_index(db: Session, instrument: Instrument, pricer: OptionPricer) -> Instrument | str:
    """The live index whose real bars drive the run, or the reason there is none."""
    if pricer.pinned is None:
        if instrument.segment == "IDX" and instrument.data_source == REAL_LIVE_SOURCE:
            return instrument
        return (
            f"{instrument.symbol} is not a real index series; real premiums need the live index "
            f"(for example {pricer.underlying}-LIVE)"
        )
    if not is_real_fno(instrument):
        return f"{instrument.symbol} is not a real option contract"
    index = db.scalar(
        select(Instrument).where(
            Instrument.symbol == f"{pricer.underlying}-LIVE",
            Instrument.data_source == REAL_LIVE_SOURCE,
        )
    )
    if index is None:
        return f"there is no stored live index for {pricer.underlying}"
    return index


def _contracts(
    db: Session, instrument: Instrument, pricer: OptionPricer, from_ts: datetime
) -> list[Instrument]:
    if pricer.pinned is not None:
        return [instrument]
    assert pricer.selector is not None
    return list(
        db.scalars(
            select(Instrument)
            .where(
                Instrument.segment == "OPT",
                Instrument.underlying_symbol == pricer.underlying,
                Instrument.data_source.in_(sorted(REAL_SOURCES)),
                Instrument.option_type.in_(pricer.rights),
                Instrument.strike.is_not(None),
                Instrument.expiry_date >= to_ist(from_ts).date(),
            )
            .order_by(Instrument.expiry_date, Instrument.strike)
        ).all()
    )


def resolve_premiums(
    db: Session,
    instrument: Instrument,
    pricer: OptionPricer,
    timeframe: str,
    from_ts: datetime,
    to_ts: datetime,
) -> PremiumData:
    """Choose the premium source for one run. Read only: no instrument or candle is created."""
    index = _real_index(db, instrument, pricer)
    if isinstance(index, str):
        return _model(index)
    rows = _candles(db, [index.id], timeframe, to_ts)
    if not any(as_utc(r.ts_utc) >= as_utc(from_ts) for r in rows):
        return _model(f"{index.symbol} has no stored {timeframe} candles in the requested range")

    by_id: dict[str, str] = {}
    for contract in _contracts(db, instrument, pricer, from_ts):
        if contract.strike is None or contract.expiry_date is None or not contract.option_type:
            continue
        by_id[contract.id] = real_contract_symbol(
            pricer.underlying, "OPT", contract.expiry_date, contract.strike, contract.option_type
        )
    # Premiums are only read from the first bar of the range on: nothing fills during warm-up.
    candles = _candles(db, sorted(by_id), timeframe, to_ts, from_ts) if by_id else []
    if not candles:
        return _model(
            f"no real {pricer.underlying} option contract has stored {timeframe} candles in the "
            "requested range"
        )

    premiums: dict[tuple[str, datetime], PremiumBar] = {}
    lines: list[str] = []
    for c in candles:
        symbol, ts = by_id[c.instrument_id], as_utc(c.ts_utc)
        premiums[(symbol, ts)] = (c.open, c.high, c.low, c.close)
        lines.append(f"{symbol},{ts.isoformat()},{c.open},{c.high},{c.low},{c.close}\n")
    digest = hashlib.sha256("".join(sorted(lines)).encode("utf-8")).hexdigest()
    used = len({c.instrument_id for c in candles})
    return PremiumData(
        source=REAL,
        label={
            "source": REAL,
            "label": REAL_LABEL,
            "note": REAL_NOTE,
            "underlying_series": index.symbol,
            "contracts_with_candles": used,
            "premium_bars": len(candles),
        },
        rows=rows,
        pricer=LiveOptionPricer(
            pricer.underlying,
            premiums=premiums,
            selector=pricer.selector,
            pinned=pricer.pinned,
            rights=pricer.rights,
        ),
        snapshot={
            "premium_source": REAL,
            "underlying_series": index.symbol,
            "underlying_data_source": index.data_source,
            "premium_candles_sha256": digest,
            "premium_bars": len(candles),
            "premium_contracts": used,
        },
    )
