"""The broker framework is generic (D92): every registered broker passes the conformance kit, and
a second broker plugs into the live runtime and the runner with no engine change."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from app.brokers import registry
from app.core.config import get_settings
from app.db.models import Instrument
from app.live import runtime as live_runtime
from tests.broker_kit import NOW, ExampleBroker, assert_conforms

SAMPLES = {
    "flattrade": {"api_key": "SAMPLE-KEY-123", "api_secret": "SAMPLE-SECRET-456"},
    "upstox": {"access_token": "SAMPLE-ANALYTICS-TOKEN-789"},
}


@pytest.fixture
def fresh_runtime(monkeypatch):
    """A clean live runtime before and after, with the runner flag off."""
    monkeypatch.setattr(get_settings(), "live_runner_enabled", False)
    monkeypatch.setattr(live_runtime, "_runtime", None)
    monkeypatch.setattr(live_runtime, "restart_needed", False)
    live_runtime.set_live(None, None)
    yield
    live_runtime.set_live(None, None)


@pytest.fixture
def example(monkeypatch) -> ExampleBroker:
    registry.descriptors()  # make sure the built-ins are loaded before adding one
    broker = ExampleBroker()
    monkeypatch.setitem(registry._REGISTRY, "example", broker)
    return broker


def test_every_registered_broker_has_a_sample_and_passes_the_kit():
    ids = [d.id for d in registry.descriptors()]
    assert ids, "at least one broker is registered"
    for broker_id in ids:
        assert broker_id in SAMPLES, f"add a sample for {broker_id} to SAMPLES"
        assert_conforms(registry.get(broker_id), SAMPLES[broker_id])


def test_the_example_broker_passes_the_kit():
    assert_conforms(ExampleBroker(), {"access_token": "TOKEN-XYZ-789", "client_id": "C1"})


def test_the_kit_rejects_a_broker_with_an_order_method():
    class Trading(ExampleBroker):
        def place_order(self) -> None:  # pragma: no cover - never called
            raise AssertionError

    with pytest.raises(AssertionError):
        assert_conforms(Trading(), {"access_token": "TOKEN-XYZ-789", "client_id": "C1"})


def _connect(client, headers, **values):
    body = {"broker_id": "example", "label": "Example", "values": values}
    created = client.post("/api/v1/broker-connections", json=body, headers=headers)
    assert created.status_code == 201, created.text
    connection_id = created.json()["id"]
    live = client.post(
        f"/api/v1/broker-connections/{connection_id}/live", json={"live": True}, headers=headers
    )
    assert live.status_code == 200
    return connection_id


def test_a_second_broker_appears_in_the_catalogue_with_its_own_form(
    client, auth_headers, example
):
    items = client.get("/api/v1/brokers", headers=auth_headers).json()["items"]
    entry = next(i for i in items if i["id"] == "example")
    assert entry["auth"] == "token"
    assert [f["name"] for f in entry["fields"]] == ["access_token", "client_id", "region"]
    bad = client.post(
        "/api/v1/broker-connections",
        json={"broker_id": "example", "label": "x", "values": {"client_id": "C1"}},
        headers=auth_headers,
    )
    assert bad.status_code == 422 and "Access token is required" in bad.text


def test_the_live_runtime_is_built_from_the_live_connections_broker(
    client, auth_headers, example, fresh_runtime
):
    assert live_runtime.get_runtime().broker_id == "flattrade"  # .env fallback
    _connect(client, auth_headers, access_token="TOKEN-XYZ-789", client_id="C1")

    runtime = live_runtime.get_runtime()
    assert runtime.broker_id == "example"
    assert runtime.stack is example.stacks[-1]
    status = client.get("/api/v1/broker/live/status", headers=auth_headers).json()
    assert status["broker_id"] == "example"
    assert status["session"]["connected"] is False
    assert status["restart_needed"] is False
    assert "TOKEN-XYZ-789" not in str(status)


def test_the_runner_trades_on_the_second_brokers_quotes_and_exchange_codes(
    client, auth_headers, example, fresh_runtime
):
    _connect(client, auth_headers, access_token="TOKEN-XYZ-789", client_id="C1")
    runtime = live_runtime.get_runtime()
    stack = example.stacks[-1]
    future = Instrument(symbol="F", exchange="NSE", segment="FUT", name="f", instrument_token="77")
    future.id = "inst-1"

    keys = runtime.runner.watch([future])
    assert keys == [("EX_FNO", "77")]  # the broker's exchange code, not Flattrade's NFO
    stack.feed.subscribe(keys)

    # A streamed tick reaches the runner's bar builder through the neutral quote type.
    stack.feed.push("EX_FNO", "77", "101.5", NOW)
    assert runtime.quotes.get("EX_FNO", "77").ltp == Decimal("101.5")
    stack.feed.push("EX_FNO", "77", "102.0", NOW + timedelta(seconds=61))
    closed = runtime.runner._closed["inst-1"]
    assert len(closed) == 1  # the first minute closed when a tick arrived in the next one
    assert runtime.quotes.get("EX_FNO", "77").ltp == Decimal("102.0")

    # A tick for a contract that is not subscribed is ignored.
    stack.feed.push("EX_FNO", "99", "5", NOW)
    assert runtime.quotes.get("EX_FNO", "99") is None

    # The REST fallback uses the same broker's pull.
    runtime.quotes._quotes.clear()
    assert runtime.runner._rest_fallback(NOW) == 1
    assert runtime.quotes.get("EX_FNO", "77").ltp == Decimal("42")


def test_login_and_logout_go_through_the_live_stack(client, auth_headers, example, fresh_runtime):
    _connect(client, auth_headers, access_token="TOKEN-XYZ-789", client_id="C1")
    stack = live_runtime.live_stack()
    redirect = client.get("/api/v1/broker/live/callback?code=ONE-TIME", follow_redirects=False)
    assert redirect.status_code == 303 and redirect.headers["location"].endswith("connected")
    assert stack.sessions.current() == "ONE-TIME"
    out = client.post("/api/v1/broker/live/logout", headers=auth_headers)
    assert out.status_code == 200 and stack.sessions.current() is None


def test_switching_broker_while_the_runner_runs_needs_a_restart(
    client, auth_headers, example, fresh_runtime, monkeypatch
):
    running = live_runtime.get_runtime()
    assert running.broker_id == "flattrade"
    monkeypatch.setattr(get_settings(), "live_runner_enabled", True)
    _connect(client, auth_headers, access_token="TOKEN-XYZ-789", client_id="C1")
    assert live_runtime.get_runtime() is running  # the running feed is not swapped
    assert live_runtime.restart_needed is True


def test_a_broker_without_live_data_cannot_feed_the_runner(
    client, auth_headers, example, fresh_runtime, monkeypatch
):
    monkeypatch.delattr(ExampleBroker, "build_live")
    _connect(client, auth_headers, access_token="TOKEN-XYZ-789", client_id="C1")
    response = client.get("/api/v1/broker/live/status", headers=auth_headers)
    assert response.status_code == 422 and "no live market data" in response.text
