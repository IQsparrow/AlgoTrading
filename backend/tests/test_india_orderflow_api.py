"""The Indian feed as the app runs it: who may see it, the saved token, start, stop, restart, the
simulated market, and that Upstox can never become the broker paper trading reads from."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.api import india_orderflow as api
from app.core.config import get_settings
from app.core.security import create_access_token
from app.db.models import User
from app.india_orderflow import preference
from app.india_orderflow import service as module
from app.india_orderflow.events import Tick
from app.india_orderflow.providers.base import FeedError, TokenEnded
from app.india_orderflow.providers.mock import (
    SIMULATED,
    SIMULATED_DEEP,
    SimulatedIndia,
    simulated_listing,
)
from app.india_orderflow.service import IndiaFlowService, Token, seconds_to_renewal
from tests.india_feed_kit import FREE_5, T0, SimulatedProvider, assert_provider_conforms, tick

BASE = "/api/v1/india-orderflow"
TOKEN = "SAMPLE-ANALYTICS-TOKEN-0123456789"


@pytest.fixture
def service(session_factory, monkeypatch) -> IndiaFlowService:
    fresh = IndiaFlowService()
    fresh.sessions = session_factory
    monkeypatch.setattr(module, "_service", fresh)
    return fresh


@pytest.fixture
def one_loop(client, service):
    """The client with one event loop for all calls, so a started feed goes on between them."""
    with client:
        yield client


def person(db, name: str, role: str) -> tuple[User, dict[str, str]]:
    user = User(email=f"{name}@example.com", password_hash="x", role=role)
    db.add(user)
    db.commit()
    return user, {"Authorization": f"Bearer {create_access_token(user.id)}"}


def save_token(client, headers, token: str = TOKEN, **values: str) -> dict[str, Any]:
    body = {
        "broker_id": "upstox",
        "label": f"Upstox {len(token)}",
        "values": {"access_token": token, **values},
    }
    answer = client.post("/api/v1/broker-connections", json=body, headers=headers)
    assert answer.status_code == 201, answer.text
    assert token not in answer.text
    return answer.json()


def wait_for(client, headers, ready) -> dict[str, Any]:
    end = time.monotonic() + 5
    while True:
        body = client.get(f"{BASE}/feed-health", headers=headers).json()
        if ready(body) or time.monotonic() > end:
            assert ready(body), body
            return body
        time.sleep(0.02)


# ---------------------------------------------------------------------- who may see it


def test_every_route_is_for_owners_only(client, db, service):
    _, member = person(db, "member", "member")
    calls = [
        ("GET", "/providers", None),
        ("GET", "/feed-health", None),
        ("GET", "/order-book?instrument_id=NSE_FO:NIFTY:2026-12-29:FUT", None),
        ("POST", "/feed/start", {"source": "simulated"}),
        ("POST", "/feed/stop", None),
        ("GET", "/watch-list", None),
        ("PUT", "/watch-list", {"items": [{"underlying": "NIFTY"}]}),
    ]
    assert len(calls) == len(api.router.routes)
    for method, path, body in calls:
        assert client.request(method, BASE + path, json=body).status_code == 401
        assert client.request(method, BASE + path, json=body, headers=member).status_code == 403
    assert not service.running


def test_another_owner_sees_that_a_feed_runs_but_none_of_its_data(
    one_loop, db, service, auth_headers, monkeypatch
):
    provider = SimulatedProvider(FREE_5)
    monkeypatch.setattr(module, "UpstoxProvider", lambda *_, **__: provider)
    service.listings["upstox"] = service.listings["simulated"]
    save_token(one_loop, auth_headers)
    assert one_loop.post(
        f"{BASE}/feed/start", json={"source": "upstox"}, headers=auth_headers
    ).json()["running"]
    wait_for(one_loop, auth_headers, lambda body: body["health"] is not None)
    _, other = person(db, "second", "owner")
    seen = one_loop.get(f"{BASE}/feed-health", headers=other).json()
    assert (seen["running"], seen["mine"], seen["health"], seen["problem"]) == (
        True,
        False,
        None,
        "",
    )
    refused = one_loop.post(f"{BASE}/feed/start", json={"source": "simulated"}, headers=other)
    assert refused.status_code == 422 and "Another owner" in refused.text
    one_loop.post(f"{BASE}/feed/stop", headers=auth_headers)


# ---------------------------------------------------------------------- start and stop


def test_the_simulated_market_starts_shows_health_and_stops(
    one_loop, db, user, service, auth_headers
):
    off = one_loop.get(f"{BASE}/feed-health", headers=auth_headers).json()
    assert off == {
        "enabled": True,
        "running": False,
        "source": None,
        "mine": True,
        "problem": "",
        "not_listed": [],
        "health": None,
    }
    one_loop.post(f"{BASE}/feed/start", json={"source": "simulated"}, headers=auth_headers)
    assert preference.load(db) == ("simulated", user.id)
    body = wait_for(
        one_loop,
        auth_headers,
        lambda b: b["health"] is not None and len(b["health"]["instruments"]) == 6,
    )
    health = body["health"]
    assert health["state"] == "LIVE" and health["provider"]["simulated"] is True
    kinds = [(line["underlying"], line["kind"]) for line in health["instruments"]]
    assert kinds == [
        ("NIFTY", "INDEX"),
        ("NIFTY", "FUT"),
        ("NIFTY", "CE"),
        ("NIFTY", "PE"),
        ("BANKNIFTY", "INDEX"),
        ("BANKNIFTY", "FUT"),
    ]
    first = service.collector
    one_loop.post(f"{BASE}/feed/start", json={"source": "simulated"}, headers=auth_headers)
    assert service.collector is first  # a second press changes nothing
    stopped = one_loop.post(f"{BASE}/feed/stop", headers=auth_headers).json()
    assert (stopped["running"], stopped["health"]) == (False, None)
    assert preference.load(db) is None


def test_upstox_needs_a_saved_token_and_the_answer_says_where(client, service, auth_headers, db):
    items = client.get(f"{BASE}/providers", headers=auth_headers).json()["providers"]
    assert [(item["id"], item["simulated"]) for item in items] == [
        ("upstox", False),
        ("simulated", True),
        ("simulated_deep", True),
    ]
    assert "Settings, Connections" in items[0]["missing"] and items[1]["missing"] == ""
    assert items[0]["capabilities"]["flow_state"] == "NOT_YET_TESTED"
    refused = client.post(f"{BASE}/feed/start", json={"source": "upstox"}, headers=auth_headers)
    assert refused.status_code == 422 and "No Upstox token" in refused.text
    assert not service.running and preference.load(db) is None
    save_token(client, auth_headers)
    answer = client.get(f"{BASE}/providers", headers=auth_headers)
    assert answer.json()["providers"][0]["missing"] == "" and TOKEN not in answer.text


def test_the_switch_and_unknown_input_are_refused(client, service, auth_headers, monkeypatch):
    odd = {"source": "binance"}
    assert client.post(f"{BASE}/feed/start", json=odd, headers=auth_headers).status_code == 422
    monkeypatch.setattr(get_settings(), "indian_orderflow_enabled", False)
    refused = client.post(f"{BASE}/feed/start", json={"source": "simulated"}, headers=auth_headers)
    assert refused.status_code == 422 and "INDIAN_ORDERFLOW_ENABLED" in refused.text
    assert client.get(f"{BASE}/feed-health", headers=auth_headers).json()["enabled"] is False


# ---------------------------------------------------------------------- the service itself


async def settle(ready) -> None:
    for _ in range(500):
        if ready():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("it did not happen in time")


async def test_the_newest_token_and_its_plan_reach_the_provider_and_an_ended_one_is_named(
    client, service, auth_headers, user, monkeypatch
):
    save_token(client, auth_headers)
    save_token(client, auth_headers, TOKEN + "-NEW", plan="plus")
    built: list[tuple[str, str]] = []

    def build(token: str, *, capabilities, **_: Any) -> SimulatedProvider:
        built.append((token, capabilities.provider))
        return SimulatedProvider(FREE_5, [tick_of_nifty(), TokenEnded("Upstox refused the token")])

    monkeypatch.setattr(module, "UpstoxProvider", build)
    service.listings["upstox"] = service.listings["simulated"]
    await service.start("upstox", user.id)
    await settle(lambda: not service.running)
    assert built == [(TOKEN + "-NEW", "UPSTOX_PLUS")]
    view = service.view(user.id)
    assert (view["running"], view["health"]["state"]) == (False, "TOKEN_ENDED")
    assert view["health"]["reason"] == "Upstox refused the token"
    await service.stop()


def tick_of_nifty() -> Tick:
    listing = simulated_listing(date(2026, 12, 29))
    return tick(listing.contracts["NSE_INDEX:NIFTY"], 2_400_000)


async def test_an_unreadable_contract_list_is_said_and_tried_again(service, user):
    naps: list[float] = []
    answers: list[Any] = [FeedError("HTTP 503"), FeedError("HTTP 503"), None]
    texts: list[str] = []

    async def listing(_watches):
        answer = answers.pop(0)
        if answer is not None:
            raise answer
        return simulated_listing(date(2026, 12, 29))

    async def sleep(seconds: float) -> None:
        naps.append(seconds)
        texts.append(service.view(user.id)["problem"])

    service.listings["simulated"], service.sleep = listing, sleep
    await service.start("simulated", user.id)
    await settle(lambda: service.collector is not None)
    assert naps == [1.0, 2.0] and "HTTP 503" in texts[0]
    assert service.view(user.id)["problem"] == ""
    await service.stop()


async def test_a_new_day_reads_the_contracts_again(service, user, monkeypatch):
    waits = [0.02, 3600.0]
    monkeypatch.setattr(module, "seconds_to_renewal", lambda _: waits.pop(0))
    read: list[int] = []

    async def listing(_watches):
        read.append(1)
        return simulated_listing(date(2026, 12, 29))

    service.listings["simulated"] = listing
    await service.start("simulated", user.id)
    await settle(lambda: service.collector is not None)
    first = service.collector
    await settle(lambda: len(read) == 2 and service.collector is not first)
    assert service.running
    await service.stop()


async def test_a_fault_in_our_own_code_ends_the_feed_with_its_kind_and_no_details(
    service, user, monkeypatch, caplog
):
    class Broken(SimulatedProvider):
        async def set_subscriptions(self, wanted):
            raise KeyError(TOKEN)

    monkeypatch.setattr(module, "SimulatedIndia", lambda **_: Broken(FREE_5))
    await service.start("simulated", user.id)
    await settle(lambda: not service.running)
    assert service.view(user.id)["problem"] == "The feed stopped on a fault (KeyError)."
    assert TOKEN not in caplog.text and "KeyError" in caplog.text
    await service.stop()


async def test_a_member_or_a_deleted_token_cannot_resume_a_feed(service, db, user):
    member, _ = person(db, "was-owner", "member")
    for user_id, why in (
        (member.id, "no longer an active owner"),
        ("gone", "no longer an active owner"),
        (user.id, "No Upstox token"),
    ):
        await service.start("upstox", user_id)
        await settle(lambda: not service.running)
        assert why in service.view(user_id)["problem"]
        await service.stop()


def test_the_day_is_renewed_at_eight_in_india():
    assert seconds_to_renewal(datetime(2026, 12, 29, 2, 0, tzinfo=UTC)) == 1800  # 07:30 IST
    assert seconds_to_renewal(datetime(2026, 12, 29, 2, 30, tzinfo=UTC)) == 86400  # 08:00 IST
    assert seconds_to_renewal(datetime(2026, 12, 29, 20, 0, tzinfo=UTC)) == 6.5 * 3600


def test_a_token_does_not_show_in_a_repr():
    assert TOKEN not in repr(Token(TOKEN, True))


# ---------------------------------------------------------------------- after a restart


async def test_a_restart_brings_the_feed_back_only_if_it_was_left_running(monkeypatch, db, user):
    import app.db.base as base
    import app.main as main

    assert main._resume_india_orderflow.__name__ == "stay_off"  # no test start-up opens a feed
    monkeypatch.undo()
    monkeypatch.setattr(base, "SessionLocal", lambda: db)
    started: list[tuple[str, str]] = []

    class Fake:
        async def start(self, *wanted: str) -> None:
            started.append(wanted)  # type: ignore[arg-type]

    monkeypatch.setattr(main, "get_india_flow_service", Fake)
    await main._resume_india_orderflow()
    assert started == []
    preference.save(db, "simulated", user.id)
    await main._resume_india_orderflow()
    assert started == [("simulated", user.id)]
    preference.save(db, "unknown-source", user.id)
    await main._resume_india_orderflow()
    preference.save(db, None)
    await main._resume_india_orderflow()
    assert len(started) == 1


# ---------------------------------------------------------------------- the simulated market


async def test_the_simulated_market_has_the_shape_of_the_free_feed_and_repeats():
    provider = SimulatedIndia(now_ms=lambda: T0, interval=0)
    assert_provider_conforms(provider)
    assert_provider_conforms(SimulatedIndia(now_ms=lambda: T0, capabilities=SIMULATED_DEEP))
    assert SIMULATED.simulated and SIMULATED.flow_state == "NOT_YET_TESTED"
    listing = simulated_listing(date(2026, 12, 26))  # a Saturday
    future = listing.futures("NIFTY", date(2026, 12, 26))[0]
    assert (future.expiry, future.tick_size) == (date(2026, 12, 29), Decimal("0.1"))
    assert simulated_listing(date(2026, 12, 29)).futures("NIFTY", date(2026, 12, 29))
    assert all("SIM|" in key for key in listing.keys.values())


# ---------------------------------------------------------------------- the broker framework


def test_upstox_cannot_become_the_live_broker_and_flattrade_stays(client, auth_headers):
    body = {
        "broker_id": "flattrade",
        "label": "Main",
        "values": {"api_key": "KEY-ONE", "api_secret": "SECRET-ONE"},
    }
    main = client.post("/api/v1/broker-connections", json=body, headers=auth_headers).json()
    path = "/api/v1/broker-connections/{}/live"
    client.post(path.format(main["id"]), json={"live": True}, headers=auth_headers)
    upstox = save_token(client, auth_headers)
    refused = client.post(path.format(upstox["id"]), json={"live": True}, headers=auth_headers)
    assert refused.status_code == 422 and "no live quotes" in refused.text
    items = client.get("/api/v1/broker-connections", headers=auth_headers).json()["items"]
    assert {item["broker_id"]: item["is_live"] for item in items} == {
        "flattrade": True,
        "upstox": False,
    }
    client.post(path.format(main["id"]), json={"live": False}, headers=auth_headers)
    checked = client.post(
        f"/api/v1/broker-connections/{upstox['id']}/check", headers=auth_headers
    ).json()
    assert checked["ok"] is True and "order-flow feed" in checked["message"]


def test_importing_one_broker_alone_does_not_hide_the_others():
    code = (
        "import app.brokers.upstox; from app.brokers import registry; "
        "print([d.id for d in registry.descriptors()])"
    )
    found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert found.stdout.strip() == "['flattrade', 'upstox']"
