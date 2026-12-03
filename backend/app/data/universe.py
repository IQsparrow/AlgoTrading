"""Instrument universe: NSE equity master (EQ series).

The indices come from the broker's index lists (app/fno/indices.py, D119). `INDEX_UNIVERSE` below
is the ten-name OFFLINE SAMPLE that existed before that: it is added only when a developer asks for
it (scripts/import_universe.py --sample-indices), and the first index-list import adopts those rows
instead of duplicating them.

Upserts are keyed on (symbol, exchange, segment), so re-running the import is safe.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Instrument

NSE_EQUITY_LIST_URL = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"

# Offline sample only; not the index list. Real indices come from the broker's files.
INDEX_UNIVERSE: tuple[tuple[str, str], ...] = (
    ("NIFTY 50", "Nifty 50 Index"),
    ("BANKNIFTY", "Nifty Bank Index"),
    ("NIFTY NEXT 50", "Nifty Next 50 Index"),
    ("NIFTY FIN SERVICE", "Nifty Financial Services Index"),
    ("NIFTY MIDCAP SELECT", "Nifty Midcap Select Index"),
    ("NIFTY IT", "Nifty IT Index"),
    ("NIFTY AUTO", "Nifty Auto Index"),
    ("NIFTY PHARMA", "Nifty Pharma Index"),
    ("NIFTY FMCG", "Nifty FMCG Index"),
    ("NIFTY METAL", "Nifty Metal Index"),
)


@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    name: str
    segment: str  # EQ or IDX
    exchange: str = "NSE"
    isin: str | None = None
    lot_size: int = 1


def _lot_size(value: str) -> int:
    try:
        lot = int(value)
    except ValueError:
        return 1
    return lot if lot > 0 else 1


def parse_nse_equity_list(text: str) -> list[InstrumentSpec]:
    """Parse NSE EQUITY_L.csv. Keeps the EQ series only, one row per symbol."""
    specs: dict[str, InstrumentSpec] = {}
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    for raw in reader:
        row = {(key or "").strip(): (value or "").strip() for key, value in raw.items()}
        if row.get("SERIES") != "EQ":
            continue
        symbol = row.get("SYMBOL", "")
        if not symbol or symbol in specs:
            continue
        specs[symbol] = InstrumentSpec(
            symbol=symbol[:50],
            name=row.get("NAME OF COMPANY", "")[:120],
            segment="EQ",
            isin=row.get("ISIN NUMBER", "")[:20] or None,
            lot_size=_lot_size(row.get("MARKET LOT", "")),
        )
    return list(specs.values())


def index_specs() -> list[InstrumentSpec]:
    return [
        InstrumentSpec(symbol=symbol, name=name, segment="IDX") for symbol, name in INDEX_UNIVERSE
    ]


def upsert_instruments(db: Session, specs: list[InstrumentSpec]) -> tuple[int, int]:
    """Insert new instruments and refresh name/ISIN/lot size of existing ones. Returns (created,
    updated)."""
    existing = {(i.symbol, i.exchange, i.segment): i for i in db.scalars(select(Instrument)).all()}
    created = updated = 0
    for spec in specs:
        key = (spec.symbol, spec.exchange, spec.segment)
        row = existing.get(key)
        if row is None:
            db.add(
                Instrument(
                    symbol=spec.symbol,
                    exchange=spec.exchange,
                    segment=spec.segment,
                    name=spec.name,
                    isin=spec.isin,
                    lot_size=spec.lot_size,
                )
            )
            created += 1
            continue
        changed = False
        for attr, value in (("name", spec.name), ("isin", spec.isin), ("lot_size", spec.lot_size)):
            if getattr(row, attr) != value:
                setattr(row, attr, value)
                changed = True
        if changed:
            updated += 1
    db.commit()
    return created, updated
