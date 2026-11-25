"""Deterministic SYNTHETIC futures contracts (D53). These are not real prices.

A contract price is the synthetic underlying bar scaled by a basis that decays to 0 at expiry.
The basis, lot size, and expiry weekday come from `app.fno.rates` and are placeholders.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.money import price as price_quant
from app.core.time import to_ist
from app.data.types import RawBar
from app.fno.expiry import monthly_expiries, weekly_expiries
from app.fno.rates import configured_lot_size, expiry_weekday, rate
from app.fno.underlyings import UNDERLYINGS

TICK = Decimal("0.05")
SOURCE = "synthetic"
# Lot-size series written for synthetic contracts (D60). Real lot rows must use another source so
# the two series never mix (D17).
LOT_SOURCE = "SYNTHETIC"


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    underlying: str
    expiry: date
    series: str  # weekly | monthly
    lot_size: int
    tick_size: Decimal = TICK

    @property
    def contract_id(self) -> str:
        return self.symbol


def contract_symbol(underlying: str, expiry: date, series: str) -> str:
    tag = "M" if series == "monthly" else "W"
    return f"{underlying}-FUT-{tag}-{expiry.isoformat()}"


def contracts_between(
    underlying: str, start: date, end: date, *, series: str = "both"
) -> list[ContractSpec]:
    """Monthly and/or weekly expiries. A date that is both is emitted once, as monthly."""
    weekday = expiry_weekday(underlying)
    lot = configured_lot_size(underlying)
    monthly = monthly_expiries(start, end, weekday) if series in ("monthly", "both") else []
    weekly = weekly_expiries(start, end, weekday) if series in ("weekly", "both") else []
    monthly_set = set(monthly)
    specs: list[ContractSpec] = []
    seen: set[date] = set()
    for expiry in sorted(set(monthly) | set(weekly)):
        if expiry in seen:
            continue
        seen.add(expiry)
        kind = "monthly" if expiry in monthly_set else "weekly"
        specs.append(
            ContractSpec(
                symbol=contract_symbol(underlying, expiry, kind),
                underlying=underlying,
                expiry=expiry,
                series=kind,
                lot_size=lot,
            )
        )
    return specs


def _tick(value: Decimal, tick: Decimal = TICK) -> Decimal:
    ticks = (value / tick).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(ticks * tick, tick)


def basis_factor(bar_date: date, expiry: date) -> Decimal:
    """1 + placeholder basis, decaying linearly to 1 at expiry. Uses only the bar date and the
    expiry."""
    days = (expiry - bar_date).days
    if days <= 0:
        return Decimal(1)
    max_days = int(str(rate("basis_max_days")))
    span = Decimal(min(days, max_days)) / Decimal(max_days)
    return Decimal(1) + (rate("basis_bps") / Decimal(10000)) * span


def scale_bar(bar: RawBar, expiry: date, tick: Decimal = TICK) -> RawBar:
    factor = basis_factor(to_ist(bar.ts_utc).date(), expiry)
    return RawBar(
        ts_utc=bar.ts_utc,
        open=_tick(bar.open * factor, tick),
        high=_tick(bar.high * factor, tick),
        low=_tick(bar.low * factor, tick),
        close=_tick(bar.close * factor, tick),
        volume=bar.volume,
    )


def scale_ohlc(
    ts: datetime,
    open_: Decimal,
    high: Decimal,
    low: Decimal,
    close: Decimal,
    volume: Decimal,
    expiry: date,
    tick: Decimal = TICK,
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    factor = basis_factor(to_ist(ts).date(), expiry)
    return (
        _tick(open_ * factor, tick),
        _tick(high * factor, tick),
        _tick(low * factor, tick),
        _tick(close * factor, tick),
    )


def snapshot_digest(specs: list[ContractSpec]) -> str:
    payload = [
        {
            "symbol": s.symbol,
            "underlying": s.underlying,
            "expiry": s.expiry.isoformat(),
            "series": s.series,
            "lot_size": s.lot_size,
        }
        for s in specs
    ]
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def synthetic_window(
    as_of: date, *, back_days: int = 40, forward_days: int = 90
) -> tuple[date, date]:
    return as_of - timedelta(days=back_days), as_of + timedelta(days=forward_days)


def all_synthetic_contracts(as_of: date) -> list[ContractSpec]:
    start, end = synthetic_window(as_of)
    out: list[ContractSpec] = []
    for underlying in UNDERLYINGS:
        out.extend(contracts_between(underlying, start, end, series="both"))
    return out


def label_price(value: Decimal) -> Decimal:
    """Quantize a generated price the same way the API does, without using float."""
    return price_quant(value)
