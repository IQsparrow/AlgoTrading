"""F&O underlyings from the broker's contract files (D119). Shared by chain, selectors, series,
backtest and paper.

The list lives in the `fno_underlyings` table, filled by the contract-file import. Nothing here
guesses: a name that is not in the table does not resolve, an expiry is one that a listed contract
has, a strike step is derived from the listed strikes, and a lot size comes from the lot history.

The five names that used to be hard-coded stay as a labelled offline sample (`SAMPLE`): the
synthetic futures, synthetic option premiums and the offline charts exist for them only.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import FnoUnderlying, Instrument, InstrumentLotSize
from app.fno.lots import LotRow, LotSizeError, lot_size_as_of
from app.fno.real_contracts import SCRIP_MASTER_LOT_SOURCE
from app.fno.scrip_master import ScripParse, ScripRow

SOURCE_FILE: Final = "scrip_master"
SOURCE_SAMPLE: Final = "synthetic_sample"
OFFLINE_NOTE: Final = " (offline sample)"

# (key, display name, kind, aliases). The migration seeds the same rows.
SAMPLE: Final[tuple[tuple[str, str, str, tuple[str, ...]], ...]] = (
    ("NIFTY", "NIFTY 50", "index", ("NIFTY 50",)),
    ("BANKNIFTY", "NIFTY BANK", "index", ("NIFTY BANK",)),
    ("RELIANCE", "RELIANCE", "stock", ()),
    ("TCS", "TCS", "stock", ()),
    ("HDFCBANK", "HDFCBANK", "stock", ()),
)
SAMPLE_KEYS: Final[tuple[str, ...]] = tuple(row[0] for row in SAMPLE)
_SAMPLE_ALIASES: Final[dict[str, str]] = {
    alias.upper(): key for key, _name, _kind, aliases in SAMPLE for alias in (key, *aliases)
}

# Names the exchange uses for one index that the file does not tie together. The contract file
# calls the underlying MIDCPNIFTY; the index list has no row with that symbol, only the index
# "NIFTY MID SELECT". Applied only when that index is in the file; reported in docs/19.
SPOT_NAME_OVERRIDES: Final[dict[str, str]] = {"MIDCPNIFTY": "NIFTY MID SELECT"}


def sample_key(symbol: str) -> str | None:
    """The sample underlying a symbol stands for, with no database. For the offline synthetic data
    only (it has no session): "NIFTY 50" and "NIFTY" are one walk."""
    return _SAMPLE_ALIASES.get(symbol.strip().upper())


def ensure_sample_underlyings(db: Session) -> int:
    """Insert the offline sample rows that are missing (a database made without the migration's
    seed). Existing rows, real or sample, are left alone. Returns rows added."""
    have = set(db.scalars(select(FnoUnderlying.key).where(FnoUnderlying.key.in_(SAMPLE_KEYS))))
    added = 0
    for key, name, kind, aliases in SAMPLE:
        if key in have:
            continue
        db.add(
            FnoUnderlying(
                key=key,
                display_name=f"{name}{OFFLINE_NOTE}",
                kind=kind,
                segment="NFO",
                aliases=[a.upper() for a in aliases],
                active=True,
                expiries={},
                source=SOURCE_SAMPLE,
                sample=True,
            )
        )
        added += 1
    db.flush()
    return added


# ------------------------------------------------------------------ lookup


def get_underlying(db: Session, key: str) -> FnoUnderlying | None:
    return db.scalar(select(FnoUnderlying).where(FnoUnderlying.key == key.strip().upper()))


def resolve_underlying(db: Session, symbol: str, *, active_only: bool = False) -> str | None:
    """The key of the underlying a symbol stands for: the key itself, or an alias such as the
    index's display name ("NIFTY 50", "NIFTY BANK"). None when the table does not know it, and,
    with `active_only`, when the underlying is no longer in the broker's file."""
    wanted = symbol.strip().upper()
    if not wanted:
        return None
    row = get_underlying(db, wanted)
    if row is None:
        row = next(
            (r for r in db.scalars(select(FnoUnderlying)) if wanted in (r.aliases or [])), None
        )
    if row is None or (active_only and not row.active):
        return None
    return row.key


def require_underlying(db: Session, symbol: str) -> FnoUnderlying:
    """The active underlying for a symbol, or a ValidationError (fail closed)."""
    key = resolve_underlying(db, symbol, active_only=True)
    row = None if key is None else get_underlying(db, key)
    if row is None:
        raise ValidationError("unknown underlying", details={"underlying": symbol[:50]})
    return row


def is_sample(db: Session, key: str) -> bool:
    row = get_underlying(db, key)
    return row is not None and row.sample


def require_sample_for_synthetic(db: Session, key: str) -> None:
    """Synthetic futures and option premiums exist for the offline sample names only. Another
    underlying has real contracts and no synthetic ones; a run that would need synthetic prices
    for it is refused instead of guessing (docs/19, D119)."""
    if not is_sample(db, key):
        raise ValidationError(
            f"{key} has no synthetic prices: they exist for the offline sample underlyings only "
            f"({', '.join(SAMPLE_KEYS)}). Use real contracts and stored real premiums.",
            details={"underlying": key},
        )


def underlying_strike_step(db: Session, key: str) -> Decimal | None:
    """The strike step derived from the listed strikes. None for a name with no listed options and
    no placeholder (never a guess). The offline sample falls back to its placeholder table."""
    from app.fno.rates import strike_step

    row = get_underlying(db, key)
    if row is None:
        return None
    if row.strike_step is not None:
        return row.strike_step
    return strike_step(key) if row.sample else None


def config_lot_size(
    db: Session,
    key: str,
    *,
    data_source: str = "real",
    fallback: int | None = None,
) -> int:
    """Lot size for a run. `data_source="synthetic"` may use placeholders only for an explicit
    offline-sample run. Every real (scrip-master) run uses listed contracts and history, never a
    placeholder. Per-leg lot history is still authoritative."""
    from app.fno.rates import configured_lot_size

    row = get_underlying(db, key)
    real = data_source != "synthetic" and (
        row is not None and row.source == SOURCE_FILE
    )
    if data_source == "synthetic":
        require_sample_for_synthetic(db, key)
        return configured_lot_size(key)
    if real:
        if fallback is not None and fallback > 0:
            return fallback
        nearest = db.scalar(
            select(Instrument.lot_size)
            .where(
                Instrument.underlying_symbol == key,
                Instrument.segment.in_(("FUT", "OPT")),
                Instrument.data_source == SOURCE_FILE,
                Instrument.active.is_(True),
                Instrument.lot_size > 0,
            )
            .order_by(Instrument.expiry_date, Instrument.segment)
            .limit(1)
        )
        if nearest:
            return int(nearest)
    if fallback is not None and fallback > 0:
        return fallback
    nearest = db.scalar(
        select(Instrument.lot_size)
        .where(
            Instrument.underlying_symbol == key,
            Instrument.segment.in_(("FUT", "OPT")),
            Instrument.data_source == SOURCE_FILE,
            Instrument.active.is_(True),
            Instrument.lot_size > 0,
        )
        .order_by(Instrument.expiry_date, Instrument.segment)
        .limit(1)
    )
    if not nearest:
        raise ValidationError(
            f"no listed contract with a lot size for {key}; refresh the contract files",
            details={"underlying": key},
        )
    return int(nearest)


def require_strike_step(db: Session, key: str) -> Decimal:
    step = underlying_strike_step(db, key)
    if step is None:
        raise ValidationError(
            f"no strike step for {key}: the contract files list no options for it",
            details={"underlying": key},
        )
    return step


# ------------------------------------------------------------------ deriving facts from a file


def derive_strike_step(rows: list[ScripRow]) -> Decimal | None:
    """The strike step, derived from the strikes of the nearest expiry that lists at least three.
    Strikes far from the money are listed wider, so only the middle half of the chain is used.
    The step is the smallest gap g in it such that most strikes there also have a strike g above
    them: that finds the grid even where the exchange has added a few off-grid strikes near the
    money (INFY lists 1580, 1594, 1600: gaps 14 and 6 on a grid of 20). With no such gap the most
    common gap is used; a tie goes to the smaller one."""
    by_expiry: dict[date, set[Decimal]] = defaultdict(set)
    for row in rows:
        if row.kind == "OPT" and row.strike is not None:
            by_expiry[row.expiry].add(row.strike)
    for expiry in sorted(by_expiry):
        strikes = sorted(by_expiry[expiry])
        if len(strikes) < 3:
            continue
        return _grid_step(strikes)
    return None


GRID_SHARE: Final = Decimal("0.8")


def _grid_step(strikes: list[Decimal]) -> Decimal:
    quarter = len(strikes) // 4
    middle = strikes[quarter : len(strikes) - quarter]
    if len(middle) < 3:
        middle = strikes
    listed = set(strikes)
    top = middle[-1]
    for gap in sorted({b - a for a, b in zip(middle, middle[1:], strict=False)}):
        starts = [s for s in middle if s + gap <= top]
        if starts and sum(1 for s in starts if s + gap in listed) >= GRID_SHARE * len(starts):
            return gap.normalize()
    gaps = Counter(b - a for a, b in zip(strikes, strikes[1:], strict=False))
    return max(gaps.items(), key=lambda item: (item[1], -item[0]))[0].normalize()


@dataclass
class UnderlyingSync:
    created: int = 0
    updated: int = 0
    deactivated: int = 0
    reactivated: int = 0


def sync_underlyings(
    db: Session, parsed: ScripParse, snapshot_date: date, *, complete: bool = True
) -> UnderlyingSync:
    """Make the table match one complete contract file: add and refresh the underlyings it lists
    (expiries from its contracts, the strike step from its strikes) and, when `complete`, mark the
    ones of this kind that it no longer lists inactive. Nothing is deleted."""
    report = UnderlyingSync()
    if not parsed.rows:
        return report
    family, venue = parsed.rows[0].family, parsed.rows[0].venue
    grouped: dict[str, list[ScripRow]] = defaultdict(list)
    for row in parsed.rows:
        grouped[row.underlying].append(row)
    held = {r.key: r for r in db.scalars(select(FnoUnderlying))}
    for key, rows in grouped.items():
        current = held.get(key)
        expiries = {
            "FUT": sorted({r.expiry.isoformat() for r in rows if r.kind == "FUT"}),
            "OPT": sorted({r.expiry.isoformat() for r in rows if r.kind == "OPT"}),
        }
        step = derive_strike_step(rows)
        if current is None:
            db.add(
                FnoUnderlying(
                    key=key,
                    display_name=key,
                    kind=family,
                    segment=venue,
                    aliases=[],
                    active=True,
                    strike_step=step,
                    expiries=expiries,
                    first_seen=snapshot_date,
                    last_seen=snapshot_date,
                    source=SOURCE_FILE,
                    sample=key in SAMPLE_KEYS,
                )
            )
            report.created += 1
            continue
        if current.source == SOURCE_FILE and current.segment != venue:
            raise ValidationError(
                "an underlying is listed on two segments",
                details={"underlying": key, "segments": [current.segment, venue]},
            )
        if not current.active:
            report.reactivated += 1
        if current.source == SOURCE_SAMPLE:
            current.display_name = key  # the file replaces the sample's label
        current.kind, current.segment, current.source = family, venue, SOURCE_FILE
        current.active = True
        current.strike_step = step
        current.expiries = expiries
        current.first_seen = current.first_seen or snapshot_date
        current.last_seen = snapshot_date
        current.sample = current.sample or key in SAMPLE_KEYS
        report.updated += 1
    if complete:
        for key, old in held.items():
            if (
                key not in grouped
                and old.source == SOURCE_FILE
                and old.kind == family
                and old.segment == venue
                and old.active
            ):
                old.active = False
                report.deactivated += 1
    db.flush()
    return report


def link_spots(db: Session) -> int:
    """Point each underlying at its spot instrument and take its display name and aliases from
    it. An index is the IDX instrument whose underlying symbol is the key (or the named override);
    a stock is its NSE equity row. A name with no match stays unlinked: nothing is guessed.
    Returns the number of links that changed."""
    indices: dict[tuple[str, str], Instrument] = {}
    equities: dict[str, Instrument] = {}
    for instrument in db.scalars(select(Instrument).where(Instrument.segment.in_(("IDX", "EQ")))):
        if instrument.segment == "IDX" and instrument.underlying_symbol:
            indices.setdefault(
                (instrument.exchange, instrument.underlying_symbol.upper()), instrument
            )
        elif instrument.segment == "EQ" and instrument.exchange == "NSE":
            equities.setdefault(instrument.symbol.upper(), instrument)
    changed = 0
    for row in db.scalars(select(FnoUnderlying).where(FnoUnderlying.source == SOURCE_FILE)):
        exchange = "NSE" if row.segment == "NFO" else "BSE"
        spot: Instrument | None
        if row.kind == "index":
            spot = indices.get((exchange, row.key))
            if spot is None and row.key in SPOT_NAME_OVERRIDES:
                spot = indices.get((exchange, SPOT_NAME_OVERRIDES[row.key]))
        else:
            spot = equities.get(row.key)
        new_id = None if spot is None else spot.id
        if row.spot_instrument_id != new_id:
            row.spot_instrument_id = new_id
            changed += 1
        if spot is not None and row.kind == "index":
            row.display_name = (spot.name or row.key)[:120]
            row.aliases = sorted(
                {a for a in (spot.symbol.upper(), (spot.name or "").upper()) if a and a != row.key}
            )
    db.flush()
    return changed


# ------------------------------------------------------------------ lot sizes


def lot_sizes_by_expiry(db: Session, key: str, today: date) -> list[dict[str, Any]]:
    """The lot size of each listed future that has not expired, as of `today`, from the lot
    history. A future with no lot row yet shows None: it is not guessed from another expiry."""
    futures = list(
        db.scalars(
            select(Instrument)
            .where(
                Instrument.underlying_symbol == key,
                Instrument.segment == "FUT",
                Instrument.active.is_(True),
                Instrument.data_source == "scrip_master",
                Instrument.expiry_date >= today,
            )
            .order_by(Instrument.expiry_date)
        )
    )
    out: list[dict[str, Any]] = []
    for future in futures:
        rows = [
            LotRow(
                effective_from=r.effective_from,
                lot_size=r.lot_size,
                instrument_id=r.instrument_id,
                underlying_symbol=r.underlying_symbol,
            )
            for r in db.scalars(
                select(InstrumentLotSize).where(
                    InstrumentLotSize.instrument_id == future.id,
                    InstrumentLotSize.source == SCRIP_MASTER_LOT_SOURCE,
                )
            )
        ]
        try:
            lot: int | None = lot_size_as_of(rows, today, instrument_id=future.id)
        except LotSizeError:
            lot = None
        assert future.expiry_date is not None
        out.append({"expiry": future.expiry_date.isoformat(), "lot_size": lot})
    return out


# ------------------------------------------------------------------ what the API shows

EXCHANGE_OF_SEGMENT: Final = {"NFO": "NSE", "BFO": "BSE"}


def _lot_today(lots: list[dict[str, Any]]) -> int | None:
    for item in lots:
        if item["lot_size"] is not None:
            return int(item["lot_size"])
    return None


def public_underlying(
    db: Session, row: FnoUnderlying, today: date, *, detail: bool = False
) -> dict[str, Any]:
    """One underlying as the API returns it. The lot size is today's, from the lot history of the
    nearest future that has not expired; None when no future is listed (nothing is guessed). The
    detail adds every future's lot and the listed expiries."""
    lots = lot_sizes_by_expiry(db, row.key, today)
    spot = None if row.spot_instrument_id is None else db.get(Instrument, row.spot_instrument_id)
    out: dict[str, Any] = {
        "key": row.key,
        "display_name": row.display_name,
        "kind": row.kind,
        "exchange": EXCHANGE_OF_SEGMENT.get(row.segment, row.segment),
        "segment": row.segment,
        "active": row.active,
        "sample": row.sample,
        "source": row.source,
        "aliases": list(row.aliases or []),
        "strike_step": None if row.strike_step is None else str(row.strike_step),
        "lot_size": _lot_today(lots),
        "spot_instrument_id": row.spot_instrument_id,
        "spot_symbol": None if spot is None else spot.symbol,
        "first_seen": None if row.first_seen is None else row.first_seen.isoformat(),
        "last_seen": None if row.last_seen is None else row.last_seen.isoformat(),
    }
    if detail:
        expiries = row.expiries or {}
        wanted = today.isoformat()
        out["lot_sizes"] = lots
        out["lot_size_today"] = out["lot_size"]
        out["expiries"] = {
            "futures": [d for d in expiries.get("FUT", []) if d >= wanted],
            "options": [d for d in expiries.get("OPT", []) if d >= wanted],
        }
        out["spot_instrument"] = (
            None
            if spot is None
            else {
                "id": spot.id,
                "symbol": spot.symbol,
                "name": spot.name,
                "exchange": spot.exchange,
                "segment": spot.segment,
                "instrument_token": spot.instrument_token,
                "tradable": spot.tradable,
            }
        )
    return out


def search_underlyings(
    db: Session,
    *,
    search: str | None = None,
    kind: str | None = None,
    exchange: str | None = None,
    active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[FnoUnderlying], int]:
    """A page of underlyings, ordered by key, and the total that matches the filters. The search
    is a case-insensitive match on the key, display name and aliases; it is a bound parameter,
    never part of the SQL text."""
    stmt = select(FnoUnderlying)
    if kind:
        stmt = stmt.where(FnoUnderlying.kind == kind)
    if exchange:
        segment = {v: k for k, v in EXCHANGE_OF_SEGMENT.items()}.get(exchange.upper())
        stmt = stmt.where(FnoUnderlying.segment == (segment or "?"))
    if active is not None:
        stmt = stmt.where(FnoUnderlying.active.is_(active))
    rows = list(db.scalars(stmt.order_by(FnoUnderlying.key)))
    if search and search.strip():
        needle = search.strip().upper()
        rows = [
            r
            for r in rows
            if needle in r.key.upper()
            or needle in (r.display_name or "").upper()
            or any(needle in a.upper() for a in (r.aliases or []))
        ]
    return rows[offset : offset + limit], len(rows)
