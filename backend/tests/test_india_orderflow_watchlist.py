"""The owner's watch list: what is stored, what is refused, and that the feed follows it."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.core.security import create_access_token
from app.db.models import FnoUnderlying, User
from app.india_orderflow import service as module
from app.india_orderflow import watchlist
from app.india_orderflow.events import BookPicture, Tick
from app.india_orderflow.instruments import Watch, resolve
from app.india_orderflow.providers.base import DepthMode, Subscription
from app.india_orderflow.providers.mock import SimulatedIndia, market_of, simulated_listing
from app.india_orderflow.service import IndiaFlowService

URL = "/api/v1/india-orderflow/watch-list"
MONDAY = date(2026, 12, 28)
NAMES = {"NIFTY": "NSE", "RELIANCE": "NSE", "SENSEX": "BSE"}


@pytest.fixture
def service(session_factory, monkeypatch) -> IndiaFlowService:
    fresh = IndiaFlowService()
    fresh.sessions = session_factory
    monkeypatch.setattr(module, "_service", fresh)
    return fresh


@pytest.fixture
def names(db) -> None:
    for key, kind, segment, active in (
        ("SENSEX", "index", "BFO", True),
        ("GONE", "stock", "NFO", False),
    ):
        db.add(
            FnoUnderlying(
                key=key,
                display_name=key,
                kind=kind,
                segment=segment,
                active=active,
                source="scrip_master",
                aliases=[],
            )
        )
    db.commit()


@pytest.fixture
def one_loop(client, service, names):
    with client:
        yield client


def line(underlying: str, **values: Any) -> dict[str, Any]:
    plain = {"future": True, "next_future": False, "strikes_around": None, "option_expiries": 1}
    return {"underlying": underlying, **plain, **values}


def put(client, headers, *items: dict[str, Any]):
    return client.put(URL, json={"items": list(items)}, headers=headers)


def second_owner(db) -> dict[str, str]:
    user = User(email="second@example.com", password_hash="x", role="owner")
    db.add(user)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}


# ---------------------------------------------------------------------- the stored list


def test_everybody_starts_with_the_same_list_and_a_saved_one_keeps_its_order(
    one_loop, db, auth_headers
):
    first = one_loop.get(URL, headers=auth_headers).json()
    assert (first["chosen"], first["limit"]) == (False, 20)
    assert [i["underlying"] for i in first["items"]] == ["NIFTY", "BANKNIFTY"]

    mine = [line("SENSEX", strikes_around=2), line("RELIANCE", next_future=True), line("nifty 50")]
    saved = put(one_loop, auth_headers, *mine)
    assert saved.status_code == 200, saved.text
    assert saved.json()["chosen"]
    assert saved.json()["items"] == [
        {**mine[0], "exchange": "BSE"},
        {**mine[1], "exchange": "NSE"},
        {**mine[2], "underlying": "NIFTY", "exchange": "NSE"},  # the other name of the same index
    ]
    assert one_loop.get(URL, headers=auth_headers).json() == saved.json()
    assert not one_loop.get(URL, headers=second_owner(db)).json()["chosen"]

    put(one_loop, auth_headers, line("RELIANCE"))
    again = one_loop.get(URL, headers=auth_headers).json()
    assert [i["underlying"] for i in again["items"]] == ["RELIANCE"]


@pytest.mark.parametrize(
    ("items", "says"),
    [
        ([], "at least 1"),
        ([line("NOPE")], "NOPE is not in the current list"),
        ([line("GONE")], "GONE is not in the current list"),
        ([line("NIFTY"), line("NIFTY 50")], "NIFTY is on the list twice"),
        ([line("NIFTY", strikes_around=6)], "less than or equal to 5"),
        ([line("NIFTY", strikes_around=-1)], "greater than or equal to 0"),
        ([line("NIFTY", option_expiries=4)], "less than or equal to 3"),
        # 2 + 2 * 9 = 20 fits on its own; one more name does not
        ([line("NIFTY", strikes_around=4), line("SENSEX")], "22 contracts"),
    ],
)
def test_a_list_that_cannot_work_is_refused_and_the_old_one_stays(
    one_loop, auth_headers, items, says
):
    put(one_loop, auth_headers, line("RELIANCE"))
    refused = put(one_loop, auth_headers, *items)
    assert refused.status_code == 422 and says in refused.text
    kept = one_loop.get(URL, headers=auth_headers).json()["items"]
    assert [i["underlying"] for i in kept] == ["RELIANCE"]


def test_the_largest_list_is_accepted(one_loop, auth_headers):
    assert put(one_loop, auth_headers, line("NIFTY", strikes_around=4)).status_code == 200


# ---------------------------------------------------------------------- what the count promises


@pytest.mark.parametrize(
    "watch",
    [
        Watch("NIFTY"),
        Watch("NIFTY", future=False),
        Watch("RELIANCE", next_future=True, strikes_around=0),
        Watch("SENSEX", exchange="BSE", strikes_around=3, option_expiries=3),
    ],
)
def test_the_count_shown_is_the_number_of_contracts_the_name_takes(watch):
    listing = simulated_listing(MONDAY, NAMES)
    spots = {name: Decimal(market_of(name).price) for name in NAMES}
    assert len(resolve(listing, [watch], MONDAY, spots)) == watchlist.most_contracts(watch)


# ---------------------------------------------------------------------- the running feed


def health(client, headers, ready) -> dict[str, Any]:
    end = time.monotonic() + 5
    while True:
        body = client.get("/api/v1/india-orderflow/feed-health", headers=headers).json()
        if (body["health"] and ready(body)) or time.monotonic() > end:
            assert body["health"] and ready(body), body
            return body
        time.sleep(0.02)


def names_of(body: dict[str, Any]) -> set[tuple[str, str]]:
    return {(c["underlying"], c["kind"]) for c in body["health"]["instruments"]}


def test_a_running_feed_follows_the_new_list_at_once_and_only_its_owners(
    one_loop, db, service, auth_headers
):
    start = "/api/v1/india-orderflow/feed/start"
    one_loop.post(start, json={"source": "simulated"}, headers=auth_headers)
    health(one_loop, auth_headers, lambda b: ("NIFTY", "CE") in names_of(b))
    before = service.collector

    assert put(one_loop, second_owner(db), line("SENSEX")).status_code == 200
    assert service.collector is before  # another owner's list is not this feed's

    put(one_loop, auth_headers, line("RELIANCE", strikes_around=0), line("SENSEX", future=False))
    wanted = {("RELIANCE", k) for k in ("EQ", "FUT", "CE", "PE")} | {("SENSEX", "INDEX")}
    body = health(one_loop, auth_headers, lambda b: names_of(b) == wanted)
    assert body["source"] == "simulated" and body["not_listed"] == []
    assert body["health"]["left_out"] == []
    one_loop.post("/api/v1/india-orderflow/feed/stop", headers=auth_headers)
    put(one_loop, auth_headers, line("NIFTY"))
    assert not service.running  # saving never starts a feed


def test_a_name_missing_from_the_contract_file_is_named(one_loop, service, auth_headers):
    async def listing(_watches):
        return simulated_listing(MONDAY, {"NIFTY": "NSE"})

    service.listings["simulated"] = listing
    put(one_loop, auth_headers, line("NIFTY"), line("RELIANCE"))
    start = "/api/v1/india-orderflow/feed/start"
    one_loop.post(start, json={"source": "simulated"}, headers=auth_headers)
    assert health(one_loop, auth_headers, lambda _: True)["not_listed"] == ["RELIANCE"]
    one_loop.post("/api/v1/india-orderflow/feed/stop", headers=auth_headers)


def row(exchange: str, name: str, kind: str = "FUT") -> dict[str, Any]:
    spot = f"{exchange}_INDEX|{name}"
    if kind == "INDEX":
        return {"instrument_type": kind, "instrument_key": spot, "segment": f"{exchange}_INDEX"}
    return {
        "instrument_type": kind, "instrument_key": f"{exchange}_FO|1", "segment": f"{exchange}_FO",
        "underlying_symbol": name, "underlying_key": spot, "tick_size": 5.0, "lot_size": 20,
        "expiry": 1798655399000,
    }  # fmt: skip


async def test_only_the_contract_files_of_the_needed_exchanges_are_read(monkeypatch):
    asked: list[str] = []

    async def fetch(exchange: str = "NSE") -> list[dict[str, Any]]:
        asked.append(exchange)
        name = {"NSE": "NIFTY", "BSE": "SENSEX"}[exchange]
        return [row(exchange, name), row(exchange, name, "INDEX"), row(exchange, "OTHER")]

    monkeypatch.setattr(module, "fetch_contract_rows", fetch)
    await module._upstox_listing([Watch("NIFTY")])
    assert asked == ["NSE"]
    asked.clear()
    both = await module._upstox_listing([Watch("NIFTY"), Watch("SENSEX", exchange="BSE")])
    assert sorted(asked) == ["BSE", "NSE"]
    assert {(c.exchange, c.underlying, c.kind) for c in both.contracts.values()} == {
        ("NSE", "NIFTY", "INDEX"),
        ("NSE", "NIFTY", "FUT"),
        ("BSE", "SENSEX", "INDEX"),
        ("BSE", "SENSEX", "FUT"),
    }
    assert both.key("BSE_INDEX:SENSEX") == "BSE_INDEX|SENSEX"


async def test_the_simulated_market_plays_a_share_with_a_book_and_dearer_later_expiries():
    listing = simulated_listing(MONDAY, NAMES)
    market = SimulatedIndia(now_ms=lambda: 1_798_430_000_000, interval=0)
    wanted = [listing.spot("RELIANCE"), *listing.futures("RELIANCE", MONDAY)]
    await market.set_subscriptions(
        [Subscription(c, c.id, DepthMode("full", 5, 50)) for c in wanted]
    )
    last: dict[str, int] = {}
    books: set[str] = set()
    async for event in market.events():
        if isinstance(event, Tick):
            last[event.contract_id] = event.last_price
        elif isinstance(event, BookPicture):
            books.add(event.contract_id)
        if len(books) == 3:
            break
    assert last[wanted[0].id] < last[wanted[1].id] < last[wanted[2].id]
