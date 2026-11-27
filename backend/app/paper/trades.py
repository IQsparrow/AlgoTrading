"""Closed paper trades, rebuilt from fills (the Journal's source).

Fills are append-only, so a closed trade is derived, never stored: first in, first out per
instrument, the same pairing the reconciliation uses for realized P&L. Money is Decimal.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

BUY, SELL = "BUY", "SELL"
LONG, SHORT = "LONG", "SHORT"
_CENT = Decimal("0.000001")  # the scale money is stored at


@dataclass(frozen=True)
class Fill:
    seq: int
    order_id: str
    deployment_id: str | None
    instrument_id: str
    side: str
    qty: int
    price: Decimal
    fee: Decimal
    ts: datetime
    reason: str


@dataclass(frozen=True)
class ClosedTrade:
    id: str  # "<entry fill seq>-<exit fill seq>": the same on every call
    instrument_id: str
    deployment_id: str | None
    direction: str
    qty: int
    entry_order_id: str
    entry_ts: datetime
    entry_price: Decimal
    exit_order_id: str
    exit_ts: datetime
    exit_price: Decimal
    gross: Decimal
    costs: Decimal
    net: Decimal
    exit_reason: str


@dataclass(frozen=True)
class OpenLot:
    instrument_id: str
    deployment_id: str | None
    direction: str
    qty: int
    entry_ts: datetime
    entry_price: Decimal


@dataclass
class _Lot:
    fill: Fill
    left: int
    fee_left: Decimal


def _share(fee_left: Decimal, part: int, whole: int) -> Decimal:
    """The fee for `part` of `whole` remaining units. The last part takes what is left, so the
    shares of one fill always add up to its fee exactly."""
    if part >= whole:
        return fee_left
    return (fee_left * part / whole).quantize(_CENT)


def pair_fills(fills: Iterable[Fill]) -> tuple[list[ClosedTrade], list[OpenLot]]:
    """Closed trades (oldest exit first) and the lots still open. A fill against the open side
    closes the oldest lots first; any surplus opens the other direction."""
    trades: list[ClosedTrade] = []
    books: dict[str, list[_Lot]] = {}
    for fill in sorted(fills, key=lambda f: (f.ts, f.seq)):
        book = books.setdefault(fill.instrument_id, [])
        remaining = fill.qty
        fee_left = fill.fee
        while remaining > 0 and book and book[0].fill.side != fill.side:
            lot = book[0]
            matched = min(lot.left, remaining)
            entry_fee = _share(lot.fee_left, matched, lot.left)
            exit_fee = _share(fee_left, matched, remaining)
            entry = lot.fill
            direction = LONG if entry.side == BUY else SHORT
            move = fill.price - entry.price if direction == LONG else entry.price - fill.price
            gross = move * matched
            costs = entry_fee + exit_fee
            trades.append(
                ClosedTrade(
                    id=f"{entry.seq}-{fill.seq}",
                    instrument_id=fill.instrument_id,
                    deployment_id=fill.deployment_id or entry.deployment_id,
                    direction=direction,
                    qty=matched,
                    entry_order_id=entry.order_id,
                    entry_ts=entry.ts,
                    entry_price=entry.price,
                    exit_order_id=fill.order_id,
                    exit_ts=fill.ts,
                    exit_price=fill.price,
                    gross=gross,
                    costs=costs,
                    net=gross - costs,
                    exit_reason=fill.reason,
                )
            )
            lot.fee_left -= entry_fee
            lot.left -= matched
            fee_left -= exit_fee
            remaining -= matched
            if lot.left == 0:
                book.pop(0)
        if remaining > 0:
            book.append(_Lot(fill, remaining, fee_left))
    open_lots = [
        OpenLot(
            instrument_id=lot.fill.instrument_id,
            deployment_id=lot.fill.deployment_id,
            direction=LONG if lot.fill.side == BUY else SHORT,
            qty=lot.left,
            entry_ts=lot.fill.ts,
            entry_price=lot.fill.price,
        )
        for book in books.values()
        for lot in book
    ]
    return trades, open_lots
