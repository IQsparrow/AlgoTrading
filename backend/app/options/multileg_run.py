"""Pricers and the premium source for a multi-leg option backtest (D111, docs/28).

Each leg gets its own pricer, built from that leg's selector. One premium source is used for
the whole run: REAL only when every leg has real candles (D108), otherwise the model for every
leg. Legs are never priced from different sources.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Candle, Instrument
from app.fno.underlyings import underlying_strike_step
from app.options.pricer import OptionPricer
from app.options.real_premiums import MODEL, MODEL_LABEL, REAL, resolve_premiums
from app.options.run import underlying_key
from app.options.selection import Selection
from app.strategies.dsl import StrategyDSL

REAL_LEGS_NOTE = (
    "Every leg is filled and marked from a stored exchange candle of its own contract. Stop and "
    "target on the net premium are tested at each bar's open and close only, because the highs "
    "and lows of different contracts did not happen at the same moment. An entry is skipped "
    "whole (REAL_PREMIUM) when any leg has no candle at the fill bar; a missing candle while "
    "the position is held refuses the run."
)


@dataclass(frozen=True)
class LegPremiums:
    source: str
    label: dict[str, Any]
    pricers: tuple[OptionPricer, ...]
    rows: list[Candle] = field(default_factory=list)  # REAL only: the real index bars
    snapshot: dict[str, Any] = field(default_factory=dict)  # REAL only: goes into the report


def leg_pricers_for(
    db: Session, dsl: StrategyDSL, instrument: Instrument, contract_mode: str
) -> tuple[OptionPricer, ...]:
    """One model pricer per leg, in leg order. Raises ValueError on a request that cannot run."""
    if dsl.options is None:
        raise ValueError("the strategy has no option legs")
    if dsl.option is not None:
        raise ValueError("use either the single option selector or the list of legs, not both")
    if dsl.risk.partial_exits is not None:
        raise ValueError("partial exits cannot be combined with multi-leg options in this version")
    if contract_mode == "continuous":
        raise ValueError("options do not use the continuous futures series")
    if instrument.segment in ("FUT", "OPT"):
        raise ValueError(
            "a multi-leg option strategy runs on the underlying (an index or a stock), not on a "
            "futures or option contract"
        )
    key = underlying_key(db, instrument)
    if key is None:
        raise ValueError("option legs need a known underlying")
    step = underlying_strike_step(db, key)
    if step is None:
        raise ValueError(f"no strike step for {key}: the contract files list no options for it")
    return tuple(
        OptionPricer(key, selector=Selection(leg.right, leg.moneyness, leg.expiry), step=step)
        for leg in dsl.options
    )


def resolve_leg_premiums(
    db: Session,
    instrument: Instrument,
    pricers: tuple[OptionPricer, ...],
    timeframe: str,
    from_ts: datetime,
    to_ts: datetime,
) -> LegPremiums:
    """Choose one premium source for all legs, before the first bar. Read only."""
    found = [resolve_premiums(db, instrument, p, timeframe, from_ts, to_ts) for p in pricers]
    real = [f for f in found if f.source == REAL and f.pricer is not None]
    if len(real) < len(found):
        missing = next(f for f in found if f.source != REAL or f.pricer is None)
        reason = str(missing.label.get("reason", "Real premiums were not used."))
        if real:
            reason += (
                " Other legs do have real candles, but legs are never priced from different "
                "sources, so the model prices every leg."
            )
        return LegPremiums(
            source=MODEL,
            label={"source": MODEL, "label": MODEL_LABEL, "reason": reason},
            pricers=pricers,
        )
    digests = [str(f.snapshot["premium_candles_sha256"]) for f in real]
    first = real[0]
    return LegPremiums(
        source=REAL,
        label={
            "source": REAL,
            "label": first.label["label"],
            "note": REAL_LEGS_NOTE,
            "underlying_series": first.label["underlying_series"],
            "legs": len(real),
        },
        pricers=tuple(f.pricer for f in real if f.pricer is not None),
        rows=first.rows,
        snapshot={
            "premium_source": REAL,
            "underlying_series": first.snapshot["underlying_series"],
            "underlying_data_source": first.snapshot["underlying_data_source"],
            "premium_candles_sha256": hashlib.sha256("\n".join(digests).encode()).hexdigest(),
            "premium_legs": [
                {
                    "leg": i,
                    "premium_candles_sha256": f.snapshot["premium_candles_sha256"],
                    "premium_bars": f.snapshot["premium_bars"],
                    "premium_contracts": f.snapshot["premium_contracts"],
                }
                for i, f in enumerate(real, start=1)
            ],
        },
    )
