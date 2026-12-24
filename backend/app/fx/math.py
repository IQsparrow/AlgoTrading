"""Pip, lot and position-size maths for Forex (docs/17 §3.3). Decimal only.

Sizes are in lots (1 lot = `contract_size` units of the base currency). Profit is made in the
quote currency and converted to the account currency with the rates the caller supplies.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from app.core.errors import ValidationError
from app.core.money import money

BUY, SELL = "BUY", "SELL"
LOT_STEP = Decimal("0.01")
ZERO = Decimal("0")
PIVOTS = ("USD",)  # a cross with no direct rate is converted through one of these

Rates = Mapping[str, Decimal]  # mid price by pair symbol, e.g. {"USDINR": Decimal("84.10")}


@dataclass(frozen=True)
class PairTerms:
    """What the maths needs to know about a pair."""

    symbol: str
    base: str
    quote: str
    pip_size: Decimal
    contract_size: int | Decimal = 100_000  # a broker symbol's size can be fractional


def units(terms: PairTerms, lots: Decimal) -> Decimal:
    return lots * terms.contract_size


def round_lots(lots: Decimal) -> Decimal:
    """Down to the lot step, so a rounded size never risks more than asked."""
    return (lots / LOT_STEP).to_integral_value(rounding=ROUND_DOWN) * LOT_STEP


def pips(terms: PairTerms, price_move: Decimal) -> Decimal:
    return price_move / terms.pip_size


def _direct(from_ccy: str, to_ccy: str, rates: Rates) -> tuple[Decimal, Decimal] | None:
    """A rate read from one pair, as (multiply by, divide by) so nothing is rounded early."""
    one = Decimal("1")
    if from_ccy == to_ccy:
        return one, one
    direct = rates.get(from_ccy + to_ccy)
    if direct is not None and direct > 0:
        return direct, one
    inverse = rates.get(to_ccy + from_ccy)
    if inverse is not None and inverse > 0:
        return one, inverse
    return None


def _fraction(from_ccy: str, to_ccy: str, rates: Rates) -> tuple[Decimal, Decimal]:
    """The conversion as (multiply by, divide by): from one pair, or through USD."""
    found = _direct(from_ccy, to_ccy, rates)
    if found is None:
        for pivot in PIVOTS:
            first, second = _direct(from_ccy, pivot, rates), _direct(pivot, to_ccy, rates)
            if first is not None and second is not None:
                found = first[0] * second[0], first[1] * second[1]
                break
    if found is None:
        raise ValidationError(
            f"no rate to convert {from_ccy} to {to_ccy}",
            details={
                "needs": [f"{from_ccy}{to_ccy}", f"{to_ccy}{from_ccy}", "or both through USD"]
            },
        )
    return found


def conversion_rate(from_ccy: str, to_ccy: str, rates: Rates) -> Decimal:
    """Units of `to_ccy` for one unit of `from_ccy`."""
    multiply, divide = _fraction(from_ccy, to_ccy, rates)
    return multiply / divide


def convert(amount: Decimal, from_ccy: str, to_ccy: str, rates: Rates) -> Decimal:
    """Multiplies before it divides, so a whole result stays whole."""
    multiply, divide = _fraction(from_ccy, to_ccy, rates)
    return amount * multiply / divide


def pip_value(terms: PairTerms, lots: Decimal, account_ccy: str, rates: Rates) -> Decimal:
    """Account-currency value of a one-pip move for `lots`."""
    in_quote = terms.pip_size * units(terms, lots)
    return money(convert(in_quote, terms.quote, account_ccy, rates))


def pnl_quote(
    terms: PairTerms, side: str, lots: Decimal, entry: Decimal, exit_: Decimal
) -> Decimal:
    """Profit in the quote currency. `side` is the entry side: BUY gains when the price rises."""
    move = exit_ - entry if side == BUY else entry - exit_
    return move * units(terms, lots)


def pnl(
    terms: PairTerms,
    side: str,
    lots: Decimal,
    entry: Decimal,
    exit_: Decimal,
    account_ccy: str,
    rates: Rates,
) -> Decimal:
    """Profit in the account currency, converted at the rates given (the rates at the exit)."""
    return money(
        convert(pnl_quote(terms, side, lots, entry, exit_), terms.quote, account_ccy, rates)
    )


def notional(terms: PairTerms, lots: Decimal, account_ccy: str, rates: Rates) -> Decimal:
    """Account-currency value of the base-currency amount traded."""
    return money(convert(units(terms, lots), terms.base, account_ccy, rates))


def margin_required(
    terms: PairTerms, lots: Decimal, leverage: Decimal, account_ccy: str, rates: Rates
) -> Decimal:
    if leverage <= 0:
        raise ValidationError("leverage must be more than 0")
    return money(notional(terms, lots, account_ccy, rates) / leverage)


@dataclass(frozen=True)
class SizeResult:
    lots: Decimal
    units: Decimal
    stop_pips: Decimal
    pip_value_per_lot: Decimal  # account currency
    risk_amount: Decimal  # account currency, at the rounded size
    risk_asked: Decimal


def position_size(
    terms: PairTerms,
    *,
    equity: Decimal,
    risk_fraction: Decimal,
    stop_pips: Decimal,
    account_ccy: str,
    rates: Rates,
    max_lots: Decimal | None = None,
) -> SizeResult:
    """Lots so that a stop `stop_pips` away loses about `risk_fraction` of `equity`.

    The size is rounded down to the lot step, so the real risk is never above the asked risk.
    A size below one step comes back as 0 lots: the caller refuses the entry.
    """
    if equity <= 0:
        raise ValidationError("equity must be more than 0")
    if not ZERO < risk_fraction <= Decimal("1"):
        raise ValidationError("risk_fraction must be above 0 and at most 1")
    if stop_pips <= 0:
        raise ValidationError("stop_pips must be more than 0")
    per_lot_quote = terms.pip_size * terms.contract_size
    per_lot = convert(per_lot_quote, terms.quote, account_ccy, rates)
    risk_asked = equity * risk_fraction
    lots = round_lots(risk_asked / (stop_pips * per_lot))
    if max_lots is not None:
        lots = min(lots, round_lots(max_lots))
    return SizeResult(
        lots=lots,
        units=units(terms, lots),
        stop_pips=stop_pips,
        pip_value_per_lot=money(per_lot),
        risk_amount=money(lots * stop_pips * per_lot),
        risk_asked=money(risk_asked),
    )
