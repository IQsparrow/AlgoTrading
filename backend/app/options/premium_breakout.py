"""Option premium breakout (rule document 1.8, D157): buy the option whose premium rises first.

For each IST day:
  1. The reference bar is the first bar that ends at or after the reference time. The strike is
     fixed from the index close of that bar, and each watched side's premium at that close is its
     reference.
  2. On each later bar's close, a side whose premium is at least `rise` above its reference has
     broken out. The caller buys it at the next bar's open.
  3. One breakout is taken per day. With two on one bar the larger rise wins; an exact tie takes
     neither on that bar.

Only closed bars are read, and nothing after the bar passed in, so a decision never changes when
later bars change. A premium that is not stored (real premiums only) is never estimated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, cast

from app.core.money import price
from app.core.time import to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.live.errors import LiveDataGap
from app.options.pricer import OptionPricer
from app.options.pricing import Right
from app.options.selection import OptionContract, Selection
from app.strategies.dsl import PremiumBreakout

HUNDRED = Decimal(100)
BREAKOUT_NOTE = (
    "Each day the strike is fixed from the index close of the reference bar and each side's "
    "premium at that close is its reference. A side whose premium closes a bar at least the "
    "rise above its reference is bought at the next bar's open. One entry a day; the entry and "
    "exit rules of the strategy are not read."
)


def sides(spec: PremiumBreakout) -> tuple[str, ...]:
    return ("CE", "PE") if spec.sides == "both" else (spec.sides,)


def side_selection(spec: PremiumBreakout, right: str) -> Selection:
    """`strike_offset` strikes out of the money: above the index for a call, below for a put."""
    offset = spec.strike_offset if right == "CE" else -spec.strike_offset
    moneyness = "ATM" if offset == 0 else f"ATM{offset:+d}"
    return Selection(cast(Right, right), moneyness, spec.expiry)


def rise_needed(spec: PremiumBreakout, reference: Decimal) -> Decimal:
    if spec.rise.method == "points":
        return spec.rise.value
    return reference * spec.rise.value / HUNDRED


@dataclass
class DayRecord:
    """What the watch saw on one day. Goes into the backtest report."""

    day: date
    reference_ts: datetime | None = None
    spot: Decimal | None = None
    references: dict[str, tuple[OptionContract, Decimal]] = field(default_factory=dict)
    breakout_ts: datetime | None = None
    side: str | None = None
    premium: Decimal | None = None
    note: str = ""
    done: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "date": self.day.isoformat(),
            "reference_ts": self.reference_ts.isoformat() if self.reference_ts else None,
            # Prices are written one way: the report is fingerprinted as text.
            "index_close": str(price(self.spot)) if self.spot is not None else None,
            "references": [
                {
                    "right": right,
                    "symbol": contract.symbol,
                    "strike": str(price(contract.strike)),
                    "expiry": contract.expiry.isoformat(),
                    "premium": str(price(premium)),
                }
                for right, (contract, premium) in self.references.items()
            ],
            "breakout_ts": self.breakout_ts.isoformat() if self.breakout_ts else None,
            "side": self.side,
            "premium": str(price(self.premium)) if self.premium is not None else None,
            "note": self.note,
        }


@dataclass(frozen=True)
class Decision:
    leg: OptionContract | None = None
    skip: str | None = None


NOTHING = Decision()


class BreakoutWatch:
    """Feed it every bar of the run in order. It keeps one `DayRecord` per day it saw."""

    def __init__(self, spec: PremiumBreakout, pricer: OptionPricer, timeframe: str) -> None:
        self.spec = spec
        self.pricer = pricer
        self.span = timedelta(seconds=INTERVAL_SECONDS[timeframe])
        self.at = time.fromisoformat(spec.reference_time)
        self.days: list[DayRecord] = []

    def step(self, bar_ts: datetime, day: date, close: Decimal, *, may_enter: bool) -> Decision:
        """`close` is the index close of the bar that opened at `bar_ts`. `may_enter` is false
        while a position is held or entries are closed; the reference is still recorded then."""
        if not self.days or self.days[-1].day != day:
            self.days.append(DayRecord(day))
        record = self.days[-1]
        if record.done:
            return NOTHING
        if record.reference_ts is None:
            ends = to_ist(bar_ts) + self.span
            if ends.date() == day and ends.time() < self.at:
                return NOTHING
            return self._reference(record, bar_ts, day, close)
        if not may_enter:
            return NOTHING
        return self._breakout(record, bar_ts, close)

    def _reference(
        self, record: DayRecord, bar_ts: datetime, day: date, close: Decimal
    ) -> Decision:
        record.reference_ts = bar_ts + self.span
        record.spot = close
        try:
            for right in sides(self.spec):
                contract = self.pricer.select_as(side_selection(self.spec, right), close, day)
                premium = self.pricer.premium(close, bar_ts, contract)
                if premium > 0:  # a premium of zero has nothing to rise from
                    record.references[right] = (contract, premium)
        except LiveDataGap as gap:
            record.references.clear()
            record.done = True
            record.note = f"no reference premium ({gap}); no entry on this day"
            return Decision(skip=f"REAL_PREMIUM: {record.note}")
        if not record.references:
            record.done = True
            record.note = "the reference premium is zero; no entry on this day"
            return Decision(skip=f"premium breakout: {record.note}")
        return NOTHING

    def _breakout(self, record: DayRecord, bar_ts: datetime, close: Decimal) -> Decision:
        found: list[tuple[Decimal, str, OptionContract, Decimal]] = []
        for right, (contract, reference) in record.references.items():
            try:
                premium = self.pricer.premium(close, bar_ts, contract)
            except LiveDataGap:
                continue  # not stored for this bar: this side cannot break out on it
            rise = premium - reference
            if rise >= rise_needed(self.spec, reference):
                # Compared in the unit of the rule, so a percent rule ranks by percent.
                size = rise if self.spec.rise.method == "points" else rise / reference
                found.append((size, right, contract, premium))
        if not found:
            return NOTHING
        found.sort(key=lambda item: item[0], reverse=True)
        if len(found) > 1 and found[0][0] == found[1][0]:
            return Decision(
                skip="premium breakout: both sides rose by the same amount; neither taken"
            )
        _, right, contract, premium = found[0]
        record.breakout_ts = bar_ts + self.span
        record.side = right
        record.premium = premium
        record.done = True
        return Decision(leg=contract)
