"""Lot size as of a trade date (D55). Pure. Never uses a row that is not yet effective."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


class LotSizeError(LookupError):
    """No lot size is known on this date. Fail closed: do not guess a future or current size."""


@dataclass(frozen=True)
class LotRow:
    effective_from: date
    lot_size: int
    instrument_id: str = ""  # "" means the underlying-level row
    underlying_symbol: str = ""


def lot_size_as_of(
    rows: list[LotRow],
    as_of: date,
    *,
    instrument_id: str = "",
    underlying_symbol: str = "",
) -> int:
    """Latest lot size with `effective_from` <= `as_of`.

    An instrument-specific row wins over the underlying row. A row dated after `as_of` is ignored,
    so adding a future revision cannot change a past trade.
    """
    specific = [
        r
        for r in rows
        if r.effective_from <= as_of
        and r.lot_size > 0
        and instrument_id
        and r.instrument_id == instrument_id
    ]
    underlying = [
        r
        for r in rows
        if r.effective_from <= as_of
        and r.lot_size > 0
        and r.instrument_id == ""
        and (not underlying_symbol or r.underlying_symbol == underlying_symbol)
    ]
    chosen = specific or underlying
    if not chosen:
        raise LotSizeError(f"no lot size effective on {as_of.isoformat()}")
    best = max(chosen, key=lambda r: r.effective_from)
    return best.lot_size


def qty_from_lots(lots: int, lot_size: int) -> int:
    """Sizing helper: lots first, then quantity. Zero when either input is not positive."""
    if lots <= 0 or lot_size <= 0:
        return 0
    return lots * lot_size


def lots_from_qty(qty: int, lot_size: int) -> int:
    if qty <= 0 or lot_size <= 0:
        return 0
    return qty // lot_size
