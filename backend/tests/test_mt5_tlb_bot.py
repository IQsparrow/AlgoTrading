# ruff: noqa: F811 (the fixtures come from test_mt5_bots)
"""The Trendline Breaker as an MT5 bot (docs/29 section 14.7): both entry modes, a limit order
that moves and is cancelled, approval and auto mode, and the netting refusal.

The hand-made bars are the BASE sequence of test_trendline_breaker (swing length 1, direction
long) scaled to EURUSD prices: a value v becomes 1.1000 + (v - 100) / 10000. History before the
first live bar is flat, so it makes no lines of its own."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from tests.test_mt5_bots import (  # noqa: F401  (fixtures)
    _bar_at,
    _bot_orders,
    _carry,
    _create,
    _decisions,
    _dep,
    _version,
    clock,
    switches,
)
from tests.test_mt5_orders import API, _ready
from tests.test_trendline_breaker import BASE

D = Decimal
ENTRY_BAR = (108, 109, 103, 107)  # bar 8: the retest, line 103


def px(v) -> str:
    return format(D("1.1") + (D(str(v)) - 100) / 10000, "f")


def model_doc(**model):
    return {
        "dsl_schema_version": "1.6",
        "meta": {"name": "TLB"},
        "context": {"timeframe": "5m"},
        "indicators": [],
        "entry": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}}
            ],
        },
        "exit": {
            "type": "group",
            "op": "AND",
            "conditions": [
                {"type": "compare", "left": "close", "op": "<", "right": {"const": "0"}}
            ],
        },
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "1"},
            "stop_loss": {"method": "percent", "value": "1"},
            "trailing_stop": {"enabled": False},
        },
        "signal_model": {
            "type": "trendline_breaker",
            "swing_length": 1,
            "direction": "long",
            **model,
        },
    }


def flat_history(request):
    out = []
    t = request["from"] - request["from"] % 300
    while t + 300 <= request["to"]:
        out.append(
            {
                "time": t,
                "open": "1.10000",
                "high": "1.10000",
                "low": "1.10000",
                "close": "1.10000",
                "tick_volume": 10,
                "spread": 20,
            }
        )
        t += 300
    return out


def setup(client, auth_headers, db, user, clock, **model):
    bridge, base = _ready(client, auth_headers)
    bridge.now_ms = lambda: int(clock.now.timestamp() * 1000)
    version_id = _version(db, user, model_doc(**{**model.pop("doc", {}), **model}))
    return bridge, base, version_id


def start_flat(client, headers, base, bridge, clock, dep_id):
    answer = client.post(f"{base}/deployments/{dep_id}/start", headers=headers)
    assert answer.status_code == 200, answer.text
    reply = bridge.check_in().json()
    for request in reply["want"]["history"]:
        for sent in bridge.send_history(request, bars=flat_history(request)):
            assert sent.status_code == 200, sent.text
    bridge.cycle()
    assert _dep(client, headers, base, dep_id)["status"] == "running"


def live(bridge, clock, n, row, late=2):
    """Bar n (0 opens at 12:00) closes and reaches the app `late` seconds after, with a price."""
    o, h, low, c = (px(v) for v in row)
    opened = _bar_at(n)
    clock.now = opened + timedelta(minutes=5, seconds=late)
    bid = D(c)
    bridge.tick("EURUSD.m", format(bid, "f"), format(bid + D("0.0002"), "f"))
    bridge.cycle()
    bar = {
        "time": int(opened.timestamp()),
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "tick_volume": 100,
        "spread": 20,
    }
    sent = bridge.send_bars("EURUSD.m", "M5", [bar])
    assert sent.status_code == 200, sent.text
    return sent


def run_bars(bridge, clock, rows, carry=True):
    for n, row in enumerate(rows):
        live(bridge, clock, n, row)
        if carry:
            _carry(clock, bridge)


def make_bot(client, headers, db, user, clock, version_id, base, bridge, **over):
    made = _create(client, headers, base, version_id, timeframe="M5", **over)
    assert made.status_code == 201, made.text
    dep_id = made.json()["id"]
    start_flat(client, headers, base, bridge, clock, dep_id)
    return dep_id


# ------------------------------------------------------------------ entry mode "close"


def test_close_mode_sends_a_market_order_at_the_retest_close_with_the_models_stop(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock)
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE + [ENTRY_BAR], carry=False)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    decision = _decisions(client, auth_headers, base, dep_id)[0]
    assert decision["outcome"] == "enter_long" and decision["order_id"] == order["id"]
    # the model's line at the retest was 1.10030 and its stop 1.10020 (the break bar's low);
    # the price at the close is the ask 1.10090; target = fill + 2 * (fill - stop)
    assert order["action"] == "market" and order["side"] == "buy" and order["volume"] == "0.01"
    assert order["sl"] == "1.10020" and order["tp"] == "1.10230"
    assert order["source"] == f"bot:{dep_id}" and order["status"] == "queued"
    assert "bots_switch" in [c["name"] for c in order["checks"]]
    assert decision["values"]["resistance"] == "none"  # the line was used by the entry


def test_close_mode_target_from_the_line_is_refused_by_the_order_checks_once_price_ran_away(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock, target_basis="line")
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE + [ENTRY_BAR], carry=False)
    (order,) = _bot_orders(client, auth_headers, base, dep_id)
    assert order["tp"] == "1.10050" and order["status"] == "rejected"  # below the ask 1.10090
    assert order["reason"].startswith("take_profit_side:")


def test_close_mode_skips_a_chase_beyond_max_chase_and_says_why(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock, max_chase="0.5")
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE + [ENTRY_BAR], carry=False)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    decision = _decisions(client, auth_headers, base, dep_id)[0]
    assert decision["outcome"] == "enter_long" and "max_chase 0.5" in decision["reason"]


def test_close_mode_in_approval_mode_waits_then_sends_the_same_order(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock)
    dep_id = make_bot(
        client, auth_headers, db, user, clock, version_id, base, bridge, mode="approval"
    )
    run_bars(bridge, clock, BASE + [ENTRY_BAR], carry=False)
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    (waiting,) = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    assert waiting["action"] == "enter" and waiting["symbol"] == "EURUSD.m"
    done = client.post(f"{API}/approvals/{waiting['id']}/approve", headers=auth_headers)
    assert done.status_code == 200, done.text
    order = done.json()["order"]
    assert order["action"] == "market" and order["sl"] == "1.10020" and order["tp"] == "1.10230"


def test_no_signal_on_a_bar_is_recorded_with_the_models_lines(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock)
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE[:7], carry=False)
    decisions = _decisions(client, auth_headers, base, dep_id)
    assert [d["outcome"] for d in decisions] == ["none"] * 7
    assert decisions[0]["values"]["resistance"].startswith("broken at 1.1005")  # bar 6: the break
    assert decisions[0]["values"]["events"].startswith("break long")
    assert _bot_orders(client, auth_headers, base, dep_id) == []


# ------------------------------------------------------------------ entry mode "limit_at_line"


def test_limit_mode_rests_at_the_line_moves_with_it_and_is_cancelled_when_the_line_is_used(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(
        client, auth_headers, db, user, clock, entry_mode="limit_at_line"
    )
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE[:7])  # bar 6 breaks: a limit waits at the line of bar 7 (104)
    (limit,) = [
        o for o in _bot_orders(client, auth_headers, base, dep_id) if o["action"] == "limit"
    ]
    assert (limit["side"], limit["price"], limit["sl"], limit["tp"]) == (
        "buy",
        "1.10040",
        "1.10020",
        "1.10080",
    )  # line 104, stop 102, target 104 + 2 * 2
    assert [p["price"] for p in bridge.orders] == ["1.10040"]

    run_bars_from(bridge, clock, [BASE[7]], 7)  # bar 7: no retest; the line falls to 103
    moves = [
        o for o in _bot_orders(client, auth_headers, base, dep_id) if o["action"] == "modify_order"
    ]
    assert len(moves) == 1 and moves[0]["price"] == "1.10030" and moves[0]["tp"] == "1.10050"
    assert [p["price"] for p in bridge.orders] == ["1.10030"] and bridge.orders[0][
        "tp"
    ] == "1.10050"

    run_bars_from(
        bridge, clock, [ENTRY_BAR], 8
    )  # bar 8: the retest uses the line: cancel the order
    cancels = [
        o for o in _bot_orders(client, auth_headers, base, dep_id) if o["action"] == "cancel_order"
    ]
    assert len(cancels) == 1 and cancels[0]["status"] == "done"
    assert bridge.orders == []
    assert all(
        o["source"] == f"bot:{dep_id}" for o in _bot_orders(client, auth_headers, base, dep_id)
    )


def test_limit_mode_is_cancelled_when_the_retest_window_ends(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(
        client, auth_headers, db, user, clock, entry_mode="limit_at_line", retest_bars=2
    )
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    rows = BASE[:7] + [(111, 113, 106, 108), (108, 110, 106, 109), (109, 111, 107, 110)]
    run_bars(bridge, clock, rows)  # bar 9 is age 3: the window of 2 has passed
    kinds = [o["action"] for o in reversed(_bot_orders(client, auth_headers, base, dep_id))]
    assert kinds[0] == "limit" and kinds[-1] == "cancel_order" and bridge.orders == []


def test_limit_mode_in_approval_mode_asks_once_and_places_the_planned_limit(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(
        client, auth_headers, db, user, clock, entry_mode="limit_at_line"
    )
    dep_id = make_bot(
        client, auth_headers, db, user, clock, version_id, base, bridge, mode="approval"
    )
    run_bars(bridge, clock, BASE[:7], carry=False)
    (waiting,) = client.get(f"{API}/approvals", headers=auth_headers).json()["items"]
    assert _bot_orders(client, auth_headers, base, dep_id) == []
    done = client.post(f"{API}/approvals/{waiting['id']}/approve", headers=auth_headers).json()
    assert done["order"]["action"] == "limit" and done["order"]["price"] == "1.10040"


def test_a_limit_order_that_fills_becomes_the_bots_position(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(
        client, auth_headers, db, user, clock, entry_mode="limit_at_line"
    )
    dep_id = make_bot(client, auth_headers, db, user, clock, version_id, base, bridge, mode="auto")
    run_bars(bridge, clock, BASE[:7])
    resting = _dep(client, auth_headers, base, dep_id)
    assert resting["open_positions"] == [] and resting["pending_entries"] == 1
    pending = bridge.orders.pop()  # the broker fills it: the order becomes a position
    bridge.positions.append(
        {
            "ticket": 5001,
            "symbol": "EURUSD.m",
            "side": "buy",
            "volume": "0.01",
            "price_open": pending["price"],
            "sl": pending["sl"],
            "tp": pending["tp"],
            "price_current": pending["price"],
            "swap": "0.00",
            "profit": "0.00",
            "time_msc": int(clock.now.timestamp() * 1000),
            "magic": 0,
            "comment": pending["comment"],
        }
    )
    bridge.cycle()
    shown = _dep(client, auth_headers, base, dep_id)
    assert [p["ticket"] for p in shown["open_positions"]] == [5001] and shown[
        "pending_entries"
    ] == 0


# ------------------------------------------------------------------ the account type


def test_a_netting_account_refuses_direction_both_and_allows_one_side(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, _ = setup(client, auth_headers, db, user, clock)
    both = _version(db, user, model_doc(direction="both"))
    only = _version(db, user, model_doc(direction="short"))
    bridge.margin_mode = "netting"
    bridge.cycle()
    refused = _create(client, auth_headers, base, both, timeframe="M5")
    assert refused.status_code == 409 and "direction" in refused.json()["error"]["message"]
    assert "netting" in refused.json()["error"]["message"]
    assert _create(client, auth_headers, base, only, timeframe="M5").status_code == 201
    bridge.margin_mode = "hedging"
    bridge.cycle()
    assert _create(client, auth_headers, base, both, timeframe="M5").status_code == 201


def test_the_bot_needs_the_models_window_of_bars_and_refuses_features_it_cannot_run(
    client, auth_headers, db, user, clock, switches
):
    bridge, base, version_id = setup(client, auth_headers, db, user, clock)
    made = _create(client, auth_headers, base, version_id, timeframe="M5").json()
    assert made["bars_needed"] == 1500 and made["strategy_version"] == 1
    doc = model_doc()
    doc["dsl_schema_version"] = "1.6"
    doc["risk"]["partial_exits"] = {
        "steps": [{"method": "rr", "value": "1", "close_percent": "50"}]
    }
    refused = _create(client, auth_headers, base, _version(db, user, doc), timeframe="M5")
    assert refused.json()["error"]["code"] == "BACKTEST_ONLY_FEATURE"


def run_bars_from(bridge, clock, rows, first):
    for n, row in enumerate(rows, start=first):
        live(bridge, clock, n, row)
        _carry(clock, bridge)
