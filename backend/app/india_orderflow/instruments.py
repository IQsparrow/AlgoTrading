"""The contract list, and which contracts a watch list means today.

Nothing here names an expiring contract: the current future, the option expiry and the strikes at
the money are found from the provider's daily file. A contract gets one id of our own; the
provider's key is kept beside it, so a recording survives a change of provider.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.time import IST
from app.india_orderflow.events import Contract

INDEX_TICK = Decimal("0.01")  # an index is a computed number, given to two decimals
# Upstox gives the tick size in paise (5.0 for a tick of 0.05 rupees). Its pages do not say so;
# a wrong unit shows at once, because every price would be refused as off the grid.
UPSTOX_TICK_UNIT = Decimal(100)
DERIVATIVES = ("FUT", "CE", "PE")


@dataclass(frozen=True)
class Listing:
    provider: str
    contracts: Mapping[str, Contract]  # by our id
    keys: Mapping[str, str]  # our id to the provider's key
    skipped: int = 0  # rows that could not be read
    _by_key: dict[str, Contract] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._by_key.update({key: self.contracts[cid] for cid, key in self.keys.items()})

    def key(self, contract_id: str) -> str:
        return self.keys[contract_id]

    def by_key(self, key: str) -> Contract | None:
        return self._by_key.get(key)

    def spot(self, underlying: str) -> Contract | None:
        """The index or the stock the derivatives are written on."""
        for contract in self.contracts.values():
            if contract.underlying == underlying and contract.kind in ("INDEX", "EQ"):
                return contract
        return None

    def futures(self, underlying: str, today: date) -> list[Contract]:
        """Futures that have not expired, nearest first. On its expiry day a future is still the
        current one; the next day the list starts with the following month."""
        found = [
            c
            for c in self.contracts.values()
            if c.underlying == underlying
            and c.kind == "FUT"
            and c.expiry is not None
            and c.expiry >= today
        ]
        return sorted(found, key=lambda c: (c.expiry, c.exchange))

    def option_expiries(self, underlying: str, today: date) -> list[date]:
        return sorted(
            {
                c.expiry
                for c in self.contracts.values()
                if c.underlying == underlying
                and c.kind in ("CE", "PE")
                and c.expiry is not None
                and c.expiry >= today
            }
        )

    def options(self, underlying: str, expiry: date) -> dict[Decimal, dict[str, Contract]]:
        """Strike to its call and put, for one expiry."""
        chain: dict[Decimal, dict[str, Contract]] = {}
        for c in self.contracts.values():
            if (
                c.underlying == underlying
                and c.expiry == expiry
                and c.kind in ("CE", "PE")
                and c.strike is not None
            ):
                chain.setdefault(c.strike, {})[c.kind] = c
        return dict(sorted(chain.items()))


@dataclass(frozen=True)
class Watch:
    """One line of the owner's watch list, in order of importance."""

    underlying: str
    exchange: str = "NSE"  # whose contract file lists it
    spot: bool = True  # the index or stock itself; the strike at the money is found from it
    future: bool = True
    next_future: bool = False
    strikes_around: int | None = None  # None: no options. 0: at the money. 1: one more each way
    option_expiries: int = 1  # how many expiries, nearest first


def at_the_money(strikes: Sequence[Decimal], spot: Decimal) -> Decimal | None:
    """The listed strike nearest the spot price; exactly between two, the higher one (as
    `app.options.selection.atm_strike` rounds)."""
    if not strikes:
        return None
    return min(strikes, key=lambda strike: (abs(strike - spot), -strike))


def resolve(
    listing: Listing,
    watches: Sequence[Watch],
    today: date,
    spots: Mapping[str, Decimal],
) -> list[Contract]:
    """The contracts the watch list means today, most important first, without repeats. Options
    appear once the spot price of their underlying is known."""
    found: dict[str, Contract] = {}

    def add(contract: Contract | None) -> None:
        if contract is not None:
            found.setdefault(contract.id, contract)

    for watch in watches:
        if watch.spot:
            add(listing.spot(watch.underlying))
        futures = listing.futures(watch.underlying, today)
        if watch.future and futures:
            add(futures[0])
        if watch.next_future and len(futures) > 1:
            add(futures[1])
        spot = spots.get(watch.underlying)
        if watch.strikes_around is None or spot is None:
            continue
        for expiry in listing.option_expiries(watch.underlying, today)[: watch.option_expiries]:
            chain = listing.options(watch.underlying, expiry)
            strikes = list(chain)
            middle = at_the_money(strikes, spot)
            if middle is None:
                continue
            at = strikes.index(middle)
            for distance in range(watch.strikes_around + 1):  # nearest strikes first
                for index in dict.fromkeys((at - distance, at + distance)):
                    if 0 <= index < len(strikes):
                        add(chain[strikes[index]].get("CE"))
                        add(chain[strikes[index]].get("PE"))
    return list(found.values())


def _expiry(value: Any) -> date:
    """Upstox gives the expiry as the last millisecond of the day in India."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("expiry is not a time")
    return datetime.fromtimestamp(value / 1000, UTC).astimezone(IST).date()


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise ValueError("not a number")
    return Decimal(str(value))


def read_upstox_rows(rows: Iterable[Mapping[str, Any]], underlyings: Collection[str]) -> Listing:
    """Upstox's daily contract file, cut down to the wanted underlyings: their futures and
    options, and the index or stock each is written on. A row that cannot be read is counted and
    left out."""
    contracts: dict[str, Contract] = {}
    keys: dict[str, str] = {}
    spot_keys: dict[str, str] = {}  # provider key of an underlying to its symbol
    spot_rows: dict[str, Mapping[str, Any]] = {}
    skipped = 0

    def keep(contract: Contract, key: str) -> None:
        nonlocal skipped
        if contract.id in contracts or contract.tick_size <= 0 or contract.lot_size <= 0:
            skipped += 1
            return
        contracts[contract.id] = contract
        keys[contract.id] = key

    for row in rows:
        kind = row.get("instrument_type")
        if kind in ("INDEX", "EQ"):
            key = row.get("instrument_key")
            if isinstance(key, str):
                spot_rows[key] = row
            continue
        if kind not in DERIVATIVES or row.get("underlying_symbol") not in underlyings:
            continue
        try:
            exchange, _, segment = str(row["segment"]).partition("_")
            if segment != "FO":
                continue
            underlying = str(row["underlying_symbol"])
            contract = Contract(
                exchange=exchange,
                segment=segment,
                underlying=underlying,
                kind=kind,
                tick_size=_decimal(row["tick_size"]) / UPSTOX_TICK_UNIT,
                lot_size=int(_decimal(row["lot_size"])),
                expiry=_expiry(row["expiry"]),
                strike=None if kind == "FUT" else _decimal(row["strike_price"]),
                weekly=row.get("weekly") is True,
            )
            key = str(row["instrument_key"])
        except (KeyError, ValueError, InvalidOperation, OverflowError, OSError):
            skipped += 1
            continue
        keep(contract, key)
        if isinstance(row.get("underlying_key"), str):
            spot_keys.setdefault(row["underlying_key"], underlying)

    for key, underlying in spot_keys.items():
        spot_row = spot_rows.get(key)
        if spot_row is None:
            continue
        try:
            exchange, _, segment = str(spot_row["segment"]).partition("_")
            is_index = spot_row["instrument_type"] == "INDEX"
            tick = INDEX_TICK if is_index else _decimal(spot_row["tick_size"]) / UPSTOX_TICK_UNIT
            keep(Contract(exchange, segment, underlying, spot_row["instrument_type"], tick, 1), key)
        except (KeyError, ValueError, InvalidOperation):
            skipped += 1
    return Listing("upstox", contracts, keys, skipped)
