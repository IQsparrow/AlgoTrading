"""Continuous futures series and rollover (docs/19 1b-a).

The active contract rolls `roll_days` trading days before expiry, at the first bar of that session.
Indicator prices are shifted only by rolls that have already happened (prefix-consistent). A
classic back-adjustment anchored on the last contract would change earlier indicator inputs when
a later roll is added, which is look-ahead. Fills always use the raw contract price. See D57.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.core.time import to_ist
from app.fno.expiry import trading_days_before
from app.fno.rates import rate
from app.fno.synthetic import ContractSpec
from app.strategies.engine import Bar

ZERO = Decimal("0")


@dataclass(frozen=True)
class RawQuote:
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    contract_id: str
    expiry: date
    roll_from_id: str | None = None
    roll_from_open: Decimal | None = None
    roll_to_open: Decimal | None = None
    instrument_id: str = ""


@dataclass(frozen=True)
class ContinuousBar:
    ts: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    contract_id: str
    expiry: date
    ind_open: Decimal
    ind_high: Decimal
    ind_low: Decimal
    ind_close: Decimal
    roll_from_id: str | None = None
    roll_from_open: Decimal | None = None

    @property
    def is_roll(self) -> bool:
        return self.roll_from_id is not None


def default_roll_days() -> int:
    return int(str(rate("roll_days_before_expiry")))


def front_and_rolled_from(
    contracts: list[ContractSpec],
    bar_date: date,
    roll_days: int,
) -> tuple[ContractSpec | None, ContractSpec | None]:
    """Return (active, contract being left) using only the calendar and expiries, not prices.

    On and after the roll date the next contract is active. `rolled_from` is the contract whose
    roll date is this session; the caller records the roll on the first bar only.
    """
    alive = [c for c in contracts if c.expiry >= bar_date]
    alive.sort(key=lambda c: c.expiry)
    if not alive:
        return None, None
    front = alive[0]
    roll = trading_days_before(front.expiry, roll_days)
    if bar_date >= roll and len(alive) > 1:
        return alive[1], front
    return front, None


def build_continuous(
    contracts: list[ContractSpec],
    bars_by_contract: dict[str, list[Bar]],
    *,
    roll_days: int | None = None,
) -> list[ContinuousBar]:
    """Stitch contract bars. `bars_by_contract` values must share timestamps (the synthetic
    series does).

    Indicator prices at index i depend only on rolls at or before i. Extending the input with a
    later roll does not change earlier indicator prices.
    """
    n_days = default_roll_days() if roll_days is None else roll_days
    ordered = sorted(contracts, key=lambda c: c.expiry)
    if not ordered:
        return []
    by_ts: dict[datetime, dict[str, Bar]] = {}
    for spec in ordered:
        for bar in bars_by_contract.get(spec.contract_id, []):
            by_ts.setdefault(bar.ts, {})[spec.contract_id] = bar
    rolled: set[str] = set()
    offset = ZERO
    out: list[ContinuousBar] = []
    for ts in sorted(by_ts):
        day = to_ist(ts).date()
        active, leaving = front_and_rolled_from(ordered, day, n_days)
        if active is None:
            continue
        raw = by_ts[ts].get(active.contract_id)
        if raw is None:
            continue
        roll_from_id: str | None = None
        roll_from_open: Decimal | None = None
        if leaving is not None and leaving.contract_id not in rolled:
            old = by_ts[ts].get(leaving.contract_id)
            if old is not None:
                roll_from_id = leaving.contract_id
                roll_from_open = old.open
                offset += old.open - raw.open
                rolled.add(leaving.contract_id)
        out.append(
            ContinuousBar(
                ts=ts,
                open=raw.open,
                high=raw.high,
                low=raw.low,
                close=raw.close,
                volume=raw.volume,
                contract_id=active.contract_id,
                expiry=active.expiry,
                ind_open=raw.open + offset,
                ind_high=raw.high + offset,
                ind_low=raw.low + offset,
                ind_close=raw.close + offset,
                roll_from_id=roll_from_id,
                roll_from_open=roll_from_open,
            )
        )
    return out


def to_sim_inputs(series: list[ContinuousBar]) -> tuple[list[Bar], dict[datetime, RawQuote]]:
    """Indicator bars for `prepare`, and raw quotes for fills. Keys are bar timestamps."""
    bars = [
        Bar(
            ts=b.ts,
            open=b.ind_open,
            high=b.ind_high,
            low=b.ind_low,
            close=b.ind_close,
            volume=b.volume,
        )
        for b in series
    ]
    quotes = {
        b.ts: RawQuote(
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            contract_id=b.contract_id,
            expiry=b.expiry,
            roll_from_id=b.roll_from_id,
            roll_from_open=b.roll_from_open,
            roll_to_open=b.open if b.roll_from_id else None,
            instrument_id=b.contract_id,
        )
        for b in series
    }
    return bars, quotes
