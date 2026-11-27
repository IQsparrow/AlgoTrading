"""The Forex pair master (docs/17 P2.1): which pairs exist and how each is quoted.

A pair is an `Instrument` (exchange "FX", segment "FX_PAIR") plus one `FxPair` row with the
quoting details. Spreads here are typical placeholders for simulation, not a broker's quote.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationError
from app.db.models import FxPair, Instrument
from app.fx import FX_EXCHANGE, FX_SEGMENT

STANDARD_LOT = 100_000
LOT_STEP = Decimal("0.01")  # a micro lot: the smallest size a position can change by
LOT_SIZES = {"standard": Decimal("1"), "mini": Decimal("0.1"), "micro": Decimal("0.01")}


@dataclass(frozen=True)
class PairSpec:
    symbol: str
    name: str
    pip_size: Decimal
    quote_precision: int
    typical_spread_pips: Decimal

    @property
    def base(self) -> str:
        return self.symbol[:3]

    @property
    def quote(self) -> str:
        return self.symbol[3:]


def _spec(symbol: str, name: str, spread: str) -> PairSpec:
    two_decimal = symbol[3:] in ("JPY", "INR")  # quoted to 0.01 pips of 0.01
    return PairSpec(
        symbol=symbol,
        name=name,
        pip_size=Decimal("0.01") if two_decimal else Decimal("0.0001"),
        quote_precision=3 if two_decimal else 5,
        typical_spread_pips=Decimal(spread),
    )


# Typical spreads are simulation defaults. The owner's cost model can override them.
DEFAULT_PAIRS: tuple[PairSpec, ...] = (
    _spec("EURUSD", "Euro / US Dollar", "0.8"),
    _spec("GBPUSD", "British Pound / US Dollar", "1.2"),
    _spec("USDJPY", "US Dollar / Japanese Yen", "1.0"),
    _spec("AUDUSD", "Australian Dollar / US Dollar", "1.0"),
    _spec("USDCAD", "US Dollar / Canadian Dollar", "1.5"),
    _spec("USDCHF", "US Dollar / Swiss Franc", "1.5"),
    _spec("USDINR", "US Dollar / Indian Rupee", "2.0"),
)


def is_fx(instrument: Instrument) -> bool:
    return instrument.exchange == FX_EXCHANGE


class ForexNotReady(ValidationError):
    code = "FOREX_NOT_AVAILABLE"


def refuse_trading(instrument: Instrument, what: str) -> None:
    """Forex paper trading is not part of this platform (D105): a broker's demo account does
    that job. Refused, so Indian fills and charges are never applied to a pair."""
    if is_fx(instrument):
        raise ForexNotReady(
            f"{what} is not available for Forex pairs; use a backtest here, "
            "or a broker's demo account to practise on live prices"
        )


def refuse_fx_only_rules(instrument: Instrument, market_sessions: object) -> None:
    """Forex market sessions mean nothing on an Indian instrument: refuse, never ignore."""
    if market_sessions and not is_fx(instrument):
        raise ValidationError(
            "this strategy uses Forex market sessions; run it on a Forex pair",
            details={"market_sessions": market_sessions},
        )


def ensure_pairs(db: Session, specs: tuple[PairSpec, ...] = DEFAULT_PAIRS) -> int:
    """Create any missing pair. Existing pairs are left as they are. Returns how many were made."""
    made = 0
    for spec in specs:
        instrument = db.scalar(
            select(Instrument).where(
                Instrument.symbol == spec.symbol, Instrument.exchange == FX_EXCHANGE
            )
        )
        if instrument is None:
            instrument = Instrument(
                symbol=spec.symbol,
                exchange=FX_EXCHANGE,
                segment=FX_SEGMENT,
                name=spec.name,
                lot_size=1,
                tick_size=spec.pip_size / 10,  # one point: a tenth of a pip
            )
            db.add(instrument)
            db.flush()
        if db.scalar(select(FxPair.id).where(FxPair.instrument_id == instrument.id)) is None:
            db.add(
                FxPair(
                    instrument_id=instrument.id,
                    base_currency=spec.base,
                    quote_currency=spec.quote,
                    pip_size=spec.pip_size,
                    quote_precision=spec.quote_precision,
                    contract_size=STANDARD_LOT,
                    typical_spread_pips=spec.typical_spread_pips,
                )
            )
            made += 1
    db.commit()
    return made


def pair_for(db: Session, instrument: Instrument) -> FxPair:
    pair = db.scalar(select(FxPair).where(FxPair.instrument_id == instrument.id))
    if pair is None:
        raise NotFoundError(f"{instrument.symbol} is not a Forex pair")
    return pair


def get_pair(db: Session, instrument_id: str) -> tuple[Instrument, FxPair]:
    instrument = db.get(Instrument, instrument_id)
    if instrument is None or not is_fx(instrument):
        raise NotFoundError("Forex pair not found", details={"instrument_id": instrument_id})
    return instrument, pair_for(db, instrument)


def list_pairs(db: Session) -> list[tuple[Instrument, FxPair]]:
    rows = db.execute(
        select(Instrument, FxPair)
        .join(FxPair, FxPair.instrument_id == Instrument.id)
        .where(Instrument.exchange == FX_EXCHANGE, Instrument.active.is_(True))
        .order_by(Instrument.symbol)
    ).all()
    return [(i, p) for i, p in rows]


def to_public(instrument: Instrument, pair: FxPair) -> dict[str, Any]:
    return {
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "name": instrument.name,
        "base_currency": pair.base_currency,
        "quote_currency": pair.quote_currency,
        "pip_size": format(pair.pip_size.normalize(), "f"),
        "point_size": format((pair.pip_size / 10).normalize(), "f"),
        "quote_precision": pair.quote_precision,
        "contract_size": pair.contract_size,
        "lot_step": str(LOT_STEP),
        "lot_sizes": {name: str(size) for name, size in LOT_SIZES.items()},
        "typical_spread_pips": format(pair.typical_spread_pips.normalize(), "f"),
        "data_source": instrument.data_source,
    }
