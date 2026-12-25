"""T-04 (D153): a reply that does not say what happened to an order is not a refusal. The order
becomes `unknown`, is never sent again, and is settled from what the terminal shows."""

from __future__ import annotations

import pytest

from tests.test_mt5_orders import (
    BUY_WITH_STOPS,
    _log,
    _one,
    _place,
    _queued,
    _ready,
    clock,
    switch_on,
)

__all__ = ["clock", "switch_on"]  # fixtures used by name below

# MQL5 TRADE_RETCODE_ERROR, _TIMEOUT and _CONNECTION: the request may have reached the server.
AMBIGUOUS = [10011, 10012, 10031]


def _answer(client, auth_headers, retcode, *, carried_out):
    """A market order whose bridge reports `rejected` with this broker return code. With
    `carried_out` the broker did act on it all the same."""
    bridge, base = _ready(client, auth_headers)
    queued = _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    sent = bridge.check_in().json()["orders"][0]
    if carried_out:
        bridge.carry_out(sent, answer=False)
    said = bridge.report(sent["id"], "rejected", "no answer from the server", retcode=retcode)
    assert said.status_code == 200, said.text
    return bridge, base, queued["id"]


@pytest.mark.parametrize("retcode", AMBIGUOUS)
def test_an_unclear_reply_is_unknown_and_then_found_at_the_broker(
    client, auth_headers, clock, switch_on, retcode
):
    bridge, base, order_id = _answer(client, auth_headers, retcode, carried_out=True)
    order = _one(client, auth_headers, base, order_id)
    assert order["status"] == "unknown" and order["finished_at"] is None
    assert str(retcode) in order["reason"]

    clock.advance(milliseconds=250)
    assert bridge.cycle()["orders"] == []  # never sent again
    bridge.cycle()
    settled = _one(client, auth_headers, base, order_id)
    assert settled["status"] == "done" and "tag" in settled["reason"]
    assert len(bridge.positions) == 1


def test_an_unclear_reply_with_no_trace_is_closed_after_a_minute(
    client, auth_headers, clock, switch_on
):
    bridge, base, order_id = _answer(client, auth_headers, 10012, carried_out=False)
    clock.advance(seconds=30)
    bridge.cycle()
    assert _one(client, auth_headers, base, order_id)["status"] == "unknown"
    clock.advance(seconds=31)
    bridge.cycle()
    gone = _one(client, auth_headers, base, order_id)
    assert gone["status"] == "expired" and "not carried out" in gone["reason"]
    assert bridge.check_in().json()["orders"] == []


def test_an_unclear_reply_still_blocks_a_second_close(client, auth_headers, clock, switch_on):
    bridge, base = _ready(client, auth_headers)
    _queued(_place(client, auth_headers, base, **BUY_WITH_STOPS))
    bridge.cycle()  # the fake terminal now holds one position
    clock.advance(seconds=1)
    bridge.cycle()
    ticket = bridge.positions[0]["ticket"]
    close = {"action": "close_position", "position_ticket": ticket}
    queued = _queued(_place(client, auth_headers, base, **close))
    sent = bridge.check_in().json()["orders"][0]
    bridge.report(sent["id"], "rejected", "timeout", retcode=10012)
    assert _one(client, auth_headers, base, queued["id"])["status"] == "unknown"

    again = _place(client, auth_headers, base, **close).json()
    assert again["status"] == "rejected"
    assert [c["name"] for c in again["checks"] if not c["ok"]] == ["no_duplicate"]


@pytest.mark.parametrize("retcode", [0, 10016, 10019, 10029])
def test_a_clear_refusal_is_still_a_refusal(client, auth_headers, clock, switch_on, retcode):
    _, base, order_id = _answer(client, auth_headers, retcode, carried_out=False)
    order = _one(client, auth_headers, base, order_id)
    assert order["status"] == "rejected" and order["finished_at"] is not None
    assert len(_log(client, auth_headers, base)["items"]) == 1
