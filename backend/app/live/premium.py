"""Option premiums from real candles (D82). Same interface as the synthetic pricer, real data.

A premium bar that is not stored raises LiveDataGap. The engine skips that bar and records a
DATA_GAP notice (D89); no premium is estimated. Expiry settlement uses intrinsic value from
15:30 IST on expiry (D59).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal

from app.core.time import as_utc
from app.fno.real_contracts import real_contract_symbol
from app.live.errors import LiveDataGap
from app.options.pricer import OptionPricer, expiry_instant, settlement
from app.options.selection import OptionContract, Selection

PremiumBar = tuple[Decimal, Decimal, Decimal, Decimal]


def _listed(contract: OptionContract) -> OptionContract:
    """The contract under its scrip-master symbol, so it matches a stored real instrument."""
    return OptionContract(
        underlying=contract.underlying,
        right=contract.right,
        strike=contract.strike,
        expiry=contract.expiry,
        symbol=real_contract_symbol(
            contract.underlying, "OPT", contract.expiry, contract.strike, contract.right
        ),
    )


class LiveOptionPricer(OptionPricer):
    def __init__(
        self,
        underlying: str,
        *,
        premiums: Mapping[tuple[str, datetime], PremiumBar],
        selector: Selection | None = None,
        pinned: OptionContract | None = None,
        rights: tuple[str, ...] | None = None,
    ) -> None:
        super().__init__(underlying, selector=selector, pinned=pinned, rights=rights)
        self._premiums = dict(premiums)

    def select(self, decision_close: Decimal, decision_date: object) -> OptionContract:
        # the base selector takes a date; the live loop passes the bar's date as `object`
        contract = super().select(decision_close, decision_date)  # type: ignore[arg-type]
        return _listed(contract)

    def select_as(
        self, selection: Selection, decision_close: Decimal, decision_date: date
    ) -> OptionContract:
        return _listed(super().select_as(selection, decision_close, decision_date))

    def premium(self, spot: Decimal, at: datetime, contract: OptionContract) -> Decimal:
        ts = as_utc(at)
        if ts >= expiry_instant(contract.expiry):
            return settlement(contract.right, contract.strike, spot)
        return self._bar(contract, ts)[3]

    def ohlc(
        self,
        open_: Decimal,
        high: Decimal,
        low: Decimal,
        close: Decimal,
        at: datetime,
        contract: OptionContract,
    ) -> PremiumBar:
        ts = as_utc(at)
        if ts >= expiry_instant(contract.expiry):
            value = settlement(contract.right, contract.strike, close)
            return value, value, value, value
        return self._bar(contract, ts)

    def _bar(self, contract: OptionContract, ts: datetime) -> PremiumBar:
        bar = self._premiums.get((contract.symbol, ts))
        if bar is None:
            raise LiveDataGap(contract.symbol, ts)
        return bar
