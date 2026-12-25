"""The contract list: rows in the shape of Upstox's daily file, the current future, the strikes
at the money, and prices put on the tick grid."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.core.time import IST
from app.india_orderflow.events import Contract
from app.india_orderflow.instruments import Watch, at_the_money, read_upstox_rows, resolve
from app.orderflow.types import InvalidData

DEC, JAN, FEB = date(2026, 12, 29), date(2027, 1, 26), date(2027, 2, 23)
WEEK_1, WEEK_2 = date(2026, 12, 22), date(2026, 12, 29)


def expiry_ms(day: date) -> int:
    """As Upstox gives it: the last moment of the day in India."""
    return int(IST.localize(datetime(day.year, day.month, day.day, 23, 59, 59)).timestamp() * 1000)


def derivative(
    number: int,
    underlying: str,
    kind: str,
    day: date,
    *,
    strike: float = 0.0,
    lot: int = 75,
    tick: float = 5.0,
    index: str = "NSE_INDEX|Nifty 50",
    weekly: bool = False,
) -> dict[str, Any]:
    return {
        "weekly": weekly,
        "segment": "NSE_FO",
        "name": underlying,
        "exchange": "NSE",
        "expiry": expiry_ms(day),
        "instrument_type": kind,
        "underlying_symbol": underlying,
        "instrument_key": f"NSE_FO|{number}",
        "lot_size": lot,
        "freeze_quantity": 1800.0,
        "exchange_token": str(number),
        "minimum_lot": lot,
        "underlying_key": index,
        "tick_size": tick,
        "underlying_type": "INDEX",
        "trading_symbol": f"{underlying} {kind}",
        "strike_price": strike,
    }


def rows() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = [
        {
            "segment": "NSE_INDEX",
            "name": "Nifty 50",
            "exchange": "NSE",
            "instrument_type": "INDEX",
            "instrument_key": "NSE_INDEX|Nifty 50",
            "exchange_token": "26000",
            "trading_symbol": "Nifty 50",
        },
        {
            "segment": "NSE_INDEX",
            "name": "Nifty Bank",
            "exchange": "NSE",
            "instrument_type": "INDEX",
            "instrument_key": "NSE_INDEX|Nifty Bank",
            "exchange_token": "26009",
            "trading_symbol": "Nifty Bank",
        },
        {
            "segment": "NSE_EQ",
            "name": "JOCIL LIMITED",
            "exchange": "NSE",
            "instrument_type": "EQ",
            "instrument_key": "NSE_EQ|INE839G01010",
            "lot_size": 1,
            "tick_size": 5.0,
            "trading_symbol": "JOCIL",
        },
    ]
    number = 50000
    for day in (JAN, DEC, FEB):  # not in order, as a file may be
        number += 1
        out.append(derivative(number, "NIFTY", "FUT", day, tick=10.0))
        number += 1
        out.append(
            derivative(
                number, "BANKNIFTY", "FUT", day, lot=35, tick=20.0, index="NSE_INDEX|Nifty Bank"
            )
        )
    for day in (WEEK_1, WEEK_2):
        for strike in range(23900, 24301, 50):
            for kind in ("CE", "PE"):
                number += 1
                out.append(
                    derivative(number, "NIFTY", kind, day, strike=float(strike), weekly=day != DEC)
                )
    out.append(derivative(60001, "FINNIFTY", "FUT", DEC))  # not on the watch list
    out.append({**derivative(60002, "NIFTY", "FUT", DEC), "expiry": "soon"})
    out.append({**derivative(60003, "NIFTY", "CE", DEC, strike=24000.0), "lot_size": 0})
    out.append({"instrument_type": "CE", "underlying_symbol": "NIFTY"})
    return out


@pytest.fixture
def listing():
    return read_upstox_rows(rows(), {"NIFTY", "BANKNIFTY"})


def test_contracts_get_our_own_id_and_keep_the_providers_key(listing):
    future = listing.contracts["NSE_FO:NIFTY:2026-12-29:FUT"]
    assert (future.kind, future.lot_size, future.tick_size) == ("FUT", 75, Decimal("0.1"))
    assert listing.key(future.id) == "NSE_FO|50003"
    assert listing.by_key("NSE_FO|50003") is future
    call = listing.contracts["NSE_FO:NIFTY:2026-12-22:24000:CE"]
    assert (call.strike, call.tick_size, call.weekly) == (Decimal("24000.0"), Decimal("0.05"), True)
    index = listing.contracts["NSE_INDEX:NIFTY"]
    assert (index.kind, index.tick_size, listing.key(index.id)) == (
        "INDEX",
        Decimal("0.01"),
        "NSE_INDEX|Nifty 50",
    )
    assert listing.spot("BANKNIFTY").id == "NSE_INDEX:BANKNIFTY"


def test_only_wanted_underlyings_are_kept_and_bad_rows_are_counted(listing):
    assert {c.underlying for c in listing.contracts.values()} == {"NIFTY", "BANKNIFTY"}
    assert listing.skipped == 3  # a bad expiry, a lot size of zero, a row with nothing in it
    assert listing.by_key("NSE_FO|60001") is None
    assert listing.by_key("NSE_EQ|INE839G01010") is None  # a stock nothing here is written on


def test_the_expiry_is_the_day_in_india():
    row = derivative(1, "IDEA", "CE", DEC, strike=22.0)
    row["expiry"] = 1706207399000  # the sample in Upstox's pages: 25 January 2024, 23:59:59 IST
    found = read_upstox_rows([row], {"IDEA"})
    assert next(iter(found.contracts.values())).expiry == date(2024, 1, 25)


@pytest.mark.parametrize(
    ("today", "current", "following"),
    [
        (date(2026, 12, 1), DEC, JAN),
        (DEC, DEC, JAN),  # on its expiry day the December future is still the current one
        (date(2026, 12, 30), JAN, FEB),  # the next day the list has rolled
        (FEB, FEB, None),
    ],
)
def test_the_current_future_rolls_the_day_after_expiry(listing, today, current, following):
    futures = listing.futures("NIFTY", today)
    assert futures[0].expiry == current
    assert (futures[1].expiry if len(futures) > 1 else None) == following
    assert listing.futures("NIFTY", date(2027, 3, 1)) == []


def ids(contracts: list[Contract]) -> list[str]:
    return [contract.id for contract in contracts]


def test_the_watch_list_starts_without_options_until_the_spot_price_is_known(listing):
    watches = [Watch("NIFTY", strikes_around=0), Watch("BANKNIFTY")]
    today = date(2026, 12, 21)
    assert ids(resolve(listing, watches, today, {})) == [
        "NSE_INDEX:NIFTY",
        "NSE_FO:NIFTY:2026-12-29:FUT",
        "NSE_INDEX:BANKNIFTY",
        "NSE_FO:BANKNIFTY:2026-12-29:FUT",
    ]
    known = resolve(listing, watches, today, {"NIFTY": Decimal("24012.35")})
    assert ids(known) == [
        "NSE_INDEX:NIFTY",
        "NSE_FO:NIFTY:2026-12-29:FUT",
        "NSE_FO:NIFTY:2026-12-22:24000:CE",  # the nearest expiry, the strike at the money
        "NSE_FO:NIFTY:2026-12-22:24000:PE",
        "NSE_INDEX:BANKNIFTY",
        "NSE_FO:BANKNIFTY:2026-12-29:FUT",
    ]


def test_strikes_around_the_money_come_nearest_first_and_the_next_expiry_follows(listing):
    watch = Watch("NIFTY", spot=False, future=False, strikes_around=1, option_expiries=2)
    found = ids(resolve(listing, [watch], date(2026, 12, 21), {"NIFTY": Decimal("24060")}))
    assert found == [
        "NSE_FO:NIFTY:2026-12-22:24050:CE",
        "NSE_FO:NIFTY:2026-12-22:24050:PE",
        "NSE_FO:NIFTY:2026-12-22:24000:CE",
        "NSE_FO:NIFTY:2026-12-22:24000:PE",
        "NSE_FO:NIFTY:2026-12-22:24100:CE",
        "NSE_FO:NIFTY:2026-12-22:24100:PE",
        "NSE_FO:NIFTY:2026-12-29:24050:CE",
        "NSE_FO:NIFTY:2026-12-29:24050:PE",
        "NSE_FO:NIFTY:2026-12-29:24000:CE",
        "NSE_FO:NIFTY:2026-12-29:24000:PE",
        "NSE_FO:NIFTY:2026-12-29:24100:CE",
        "NSE_FO:NIFTY:2026-12-29:24100:PE",
    ]
    # After the first weekly expiry the next one is the nearest.
    later = resolve(listing, [watch], date(2026, 12, 23), {"NIFTY": Decimal("24060")})
    assert later[0].expiry == WEEK_2 and len(later) == 6


def test_next_future_and_the_edge_of_the_strike_list(listing):
    watch = Watch("NIFTY", spot=False, next_future=True, strikes_around=1)
    found = ids(resolve(listing, [watch], date(2026, 12, 21), {"NIFTY": Decimal("25000")}))
    assert found == [
        "NSE_FO:NIFTY:2026-12-29:FUT",
        "NSE_FO:NIFTY:2027-01-26:FUT",
        "NSE_FO:NIFTY:2026-12-22:24300:CE",  # the highest strike listed: nothing above it
        "NSE_FO:NIFTY:2026-12-22:24300:PE",
        "NSE_FO:NIFTY:2026-12-22:24250:CE",
        "NSE_FO:NIFTY:2026-12-22:24250:PE",
    ]
    assert resolve(listing, [Watch("SENSEX", strikes_around=0)], DEC, {"SENSEX": Decimal(1)}) == []


def test_at_the_money_is_the_nearest_listed_strike_and_a_tie_goes_up():
    strikes = [Decimal(s) for s in (23950, 24000, 24050)]
    assert at_the_money(strikes, Decimal("24024.99")) == 24000
    assert at_the_money(strikes, Decimal("24025")) == 24050
    assert at_the_money(strikes, Decimal("30000")) == 24050
    assert at_the_money([], Decimal("24000")) is None


def test_a_price_goes_on_the_tick_grid_and_one_off_it_is_refused():
    option = Contract("NSE", "FO", "NIFTY", "CE", Decimal("0.05"), 75, DEC, Decimal(24000))
    assert option.ticks(213.45) == 4269
    assert option.ticks(0.1 + 0.2) == 6  # 0.30000000000000004: float noise, not off the grid
    assert option.ticks(Decimal("213.45")) == 4269
    assert option.price_text(4269) == "213.45"
    assert option.price_text(Decimal("4269.5")) == "213.48"  # a half tick, shown to two places
    for bad in (213.47, -1.0, float("nan"), float("inf"), "abc", True, None, 5):
        with pytest.raises(InvalidData):
            option.ticks(bad)  # type: ignore[arg-type]
    assert option.id == "NSE_FO:NIFTY:2026-12-29:24000:CE"
    assert option.venue == "NSE_FO"
