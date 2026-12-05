"""Index and equity instruments from the broker's index lists (D119).

The NSE list (NSE_Equity) holds every NSE index with its broker token, India VIX included; the BSE
list (BSE_Equity) holds the BSE indices. They become `IDX` instruments, so charts and watchlists
can show all of them. An index that no strategy can trade is flagged `tradable = False`.

An existing instrument is updated in place when its symbol is the list's symbol or name, so the
charts, watchlists and candles of the ten placeholder indices (docs/19, before D119) keep their
rows and gain a token.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Instrument
from app.fno.scrip_master import IndexParse

# Placeholder names of the old hard-coded index set that the lists spell differently, to the
# list's symbol. Only these two: the others match by symbol or display name.
LEGACY_INDEX_SYMBOLS: Final[dict[str, str]] = {
    "NIFTY FIN SERVICE": "FINNIFTY",
    "NIFTY MIDCAP SELECT": "NIFTY MID SELECT",
}
# An index nobody can trade: the volatility index, and the exchange's own test indices.
NOT_TRADABLE_SYMBOLS: Final = frozenset({"INDIAVIX"})
NOT_TRADABLE_MARKERS: Final = ("NSETEST",)


def index_tradable(symbol: str, name: str) -> bool:
    text = f"{symbol} {name}".upper()
    return symbol.upper() not in NOT_TRADABLE_SYMBOLS and not any(
        marker in text for marker in NOT_TRADABLE_MARKERS
    )


@dataclass
class IndexImport:
    created: int = 0
    updated: int = 0
    deactivated: int = 0
    not_tradable: int = 0
    equities_created: int = 0
    equities_updated: int = 0


def import_index_list(
    db: Session, parsed: IndexParse, *, wanted_equities: set[str] | None = None
) -> IndexImport:
    """Upsert the list's indices as IDX instruments (and, for the NSE list, the equity rows of
    the F&O stock underlyings in `wanted_equities`, so a stock's spot instrument has its token).
    With a complete list, an index that has a token from an earlier list and is no longer listed
    becomes inactive."""
    report = IndexImport()
    exchange = parsed.exchange
    held = {
        i.symbol.upper(): i
        for i in db.scalars(
            select(Instrument).where(Instrument.exchange == exchange, Instrument.segment == "IDX")
        )
    }
    by_list_symbol = {new.upper(): old for old, new in LEGACY_INDEX_SYMBOLS.items()}
    matched: set[str] = set()
    for item in parsed.indices:
        found = None
        for name in (
            item.symbol.upper(),
            item.name.upper(),
            by_list_symbol.get(item.symbol.upper()),
        ):
            candidate = held.get(name) if name else None
            if candidate is not None and candidate.id not in matched:
                found = candidate
                break
        tradable = index_tradable(item.symbol, item.name)
        report.not_tradable += 0 if tradable else 1
        if found is None:
            found = Instrument(
                symbol=item.symbol.upper(),
                exchange=exchange,
                segment="IDX",
                name=item.name[:120],
                lot_size=1,
                data_source="scrip_master",
                active=True,
            )
            db.add(found)
            db.flush()
            held[found.symbol.upper()] = found
            report.created += 1
        else:
            report.updated += 1
        matched.add(found.id)
        found.instrument_token = item.token
        found.name = item.name[:120]
        found.underlying_symbol = item.symbol.upper()
        found.data_source = "scrip_master"
        found.tradable = tradable
        found.active = True
    for instrument in held.values():
        if (
            instrument.id not in matched
            and instrument.instrument_token
            and instrument.data_source in ("", "scrip_master")
            and instrument.active
        ):
            instrument.active = False
            report.deactivated += 1

    wanted = {w.upper() for w in (wanted_equities or set())}
    if wanted and exchange == "NSE":
        equities = {
            i.symbol.upper(): i
            for i in db.scalars(
                select(Instrument).where(Instrument.exchange == "NSE", Instrument.segment == "EQ")
            )
        }
        for key in sorted(wanted):
            listed = parsed.equities.get(key)
            if listed is None:
                continue
            equity = equities.get(key)
            if equity is None:
                db.add(
                    Instrument(
                        symbol=listed.symbol,
                        exchange="NSE",
                        segment="EQ",
                        name=listed.symbol,
                        lot_size=1,
                        instrument_token=listed.token,
                        data_source="scrip_master",
                        active=True,
                    )
                )
                report.equities_created += 1
            elif equity.instrument_token != listed.token:
                equity.instrument_token = listed.token
                equity.data_source = "scrip_master"
                report.equities_updated += 1
    db.flush()
    return report
