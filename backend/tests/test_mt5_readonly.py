"""MT5 bridge, step 1 (docs/29 section 10): symbols, watch list, quotes, positions, orders,
deals and price history. Read-only: no order is ever queued."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from app.core.security import create_access_token
from app.core.time import now_utc
from app.db.models import (
    Candle,
    Instrument,
    Mt5Connection,
    Mt5Deal,
    Mt5HistoryRequest,
    Mt5Symbol,
    User,
)
from app.fx.data import fx_refusal
from app.mt5 import account_data, clean, history, symbols
from tests.mt5_fake_bridge import (
    CHECK_IN,
    DEALS,
    HISTORY,
    SYMBOLS,
    FakeBridge,
    deal,
    epoch,
    make_bars,
    pending,
    position,
    symbol,
)

API = "/api/v1/mt5"
MONDAY = epoch(2026, 1, 5)


@pytest.fixture(autouse=True)
def no_spacing(monkeypatch):
    """Tests call faster than a real bridge; the spacing rule has its own test (test_mt5.py)."""
    monkeypatch.setattr("app.mt5.service.MIN_INTERVAL", timedelta(0))


def _setup(client, headers, label="JustMarkets demo"):
    made = client.post(f"{API}/connections", json={"label": label}, headers=headers)
    assert made.status_code == 201, made.text
    connection_id = made.json()["connection"]["id"]
    return FakeBridge(client, made.json()["token"]), f"{API}/connections/{connection_id}"


def _synced(client, headers):
    """A connection whose symbol list has been sent, as on first connect."""
    bridge, base = _setup(client, headers)
    reply = bridge.cycle()
    assert reply["want"]["symbols"] is True
    return bridge, base


def _shown(client, headers, base):
    return client.get(base.rsplit("/", 2)[0] + "/connections", headers=headers).json()["items"][0]


def _request(client, headers, base, name, timeframe, start, end):
    made = client.post(
        f"{base}/history-requests",
        json={"symbol": name, "timeframe": timeframe, "from": start, "to": end},
        headers=headers,
    )
    assert made.status_code == 201, made.text
    return made.json()


def _requests(client, headers, base):
    return client.get(f"{base}/history-requests", headers=headers).json()["items"]


def _candles(client, headers, base, name, timeframe, **extra):
    got = client.get(
        f"{base}/candles", params={"symbol": name, "timeframe": timeframe, **extra}, headers=headers
    )
    assert got.status_code == 200, got.text
    return got.json()


def _other_user(db):
    other = User(email="mt5-other@example.com", password_hash="x")
    db.add(other)
    db.commit()
    return {"Authorization": f"Bearer {create_access_token(other.id)}"}


# ------------------------------------------------------------------ symbols


def test_the_first_check_in_asks_for_symbols_and_chunks_of_200_are_stored(client, auth_headers):
    bridge, base = _setup(client, auth_headers)
    bridge.symbols = [symbol(f"SYM{i:03d}.m") for i in range(450)]
    first = bridge.check_in().json()["want"]
    want = {"symbols": True, "watch": [], "history": [], "deals_from_msc": None, "bars": []}
    assert first == want
    sent = bridge.send_symbols()
    assert [r.status_code for r in sent] == [200, 200, 200]
    assert [r.json()["stored"] for r in sent] == [200, 200, 50]
    assert [r.json()["complete"] for r in sent] == [False, False, True]

    listed = client.get(f"{base}/symbols", params={"limit": 5}, headers=auth_headers).json()
    assert listed["total"] == 450 and len(listed["items"]) == 5
    page = client.get(f"{base}/symbols", params={"limit": 500, "offset": 400}, headers=auth_headers)
    assert len(page.json()["items"]) == 50
    shown = client.get(f"{API}/connections", headers=auth_headers).json()["items"][0]
    assert shown["symbols_count"] == 450 and shown["symbols_synced_at"] is not None
    assert shown["server_utc_offset_seconds"] == 7200 and shown["watch_count"] == 0
    assert bridge.check_in().json()["want"]["symbols"] is False  # synced; not asked again


def test_a_symbol_missing_from_a_complete_set_is_marked_inactive_not_deleted(
    client, auth_headers, db
):
    bridge, base = _synced(client, auth_headers)
    assert client.get(f"{base}/symbols", headers=auth_headers).json()["total"] == 3
    keep = [s for s in bridge.symbols if s["name"] != "USDJPY.m"]
    assert all(r.status_code == 200 for r in bridge.send_symbols(keep))
    everything = client.get(f"{base}/symbols", headers=auth_headers).json()
    assert everything["total"] == 3  # not deleted
    inactive = client.get(f"{base}/symbols", params={"active": "false"}, headers=auth_headers)
    assert [s["name"] for s in inactive.json()["items"]] == ["USDJPY.m"]
    assert (
        client.get(f"{base}/symbols", params={"active": "true"}, headers=auth_headers).json()[
            "total"
        ]
        == 2
    )
    assert (
        client.get(f"{API}/connections", headers=auth_headers).json()["items"][0]["symbols_count"]
        == 2
    )
    assert db.scalar(select(func.count(Mt5Symbol.id))) == 3
    assert all(r.status_code == 200 for r in bridge.send_symbols())  # it comes back
    assert (
        client.get(f"{base}/symbols", params={"active": "false"}, headers=auth_headers).json()[
            "total"
        ]
        == 0
    )


def test_a_partial_set_does_not_mark_anything_inactive(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    bridge.symbols = [symbol(f"A{i:03d}") for i in range(300)]
    first = client.post(
        SYMBOLS,
        json={"token": bridge.token, "chunk": 0, "chunks": 2, "symbols": bridge.symbols[:200]},
    )
    assert first.status_code == 200 and first.json()["complete"] is False
    still = client.get(f"{base}/symbols", params={"active": "true"}, headers=auth_headers)
    assert still.json()["total"] == 203  # the old three are untouched until the set is complete


def test_chunks_must_arrive_in_order_and_stay_within_200(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    skipped = client.post(
        SYMBOLS, json={"token": bridge.token, "chunk": 1, "chunks": 3, "symbols": []}
    )
    assert skipped.status_code == 422 and "in order" in skipped.json()["error"]["message"]
    too_many = [symbol(f"B{i:03d}") for i in range(201)]
    refused = client.post(
        SYMBOLS, json={"token": bridge.token, "chunk": 0, "chunks": 1, "symbols": too_many}
    )
    assert refused.status_code == 422
    twice = client.post(
        SYMBOLS,
        json={
            "token": bridge.token,
            "chunk": 0,
            "chunks": 1,
            "symbols": [symbol("DUP"), symbol("DUP")],
        },
    )
    assert twice.status_code == 422
    assert client.get(f"{base}/symbols", headers=auth_headers).json()["total"] == 3


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("point", 0.00001),  # a number, not a string
        ("point", "0"),
        ("volume_step", "0"),
        ("volume_min", "0"),
        ("volume_max", "0.001"),  # below the minimum
        ("tick_value", "lots"),
        ("digits", 11),
        ("trade_mode", "full"),
        ("stops_level", -1),
        ("name", ""),
        ("name", "x" * 51),
        ("name", " padded"),
        ("sessions", {"funday": []}),
        ("sessions", {"mon": [["09:00", "25:00"]]}),
        ("sessions", {"mon": [["24:00", "24:00"]]}),
        ("sessions", {"mon": [["9:00", "17:00"]]}),
        ("sessions", {"mon": [["09:00"]]}),
        ("sessions", {"mon": [["09:00", "17:00"]] * 11}),
    ],
)
def test_a_bad_symbol_refuses_its_whole_chunk(client, auth_headers, field, value):
    bridge, base = _synced(client, auth_headers)
    bad = {**symbol("BAD.m"), field: value}
    refused = client.post(
        SYMBOLS,
        json={"token": bridge.token, "chunk": 0, "chunks": 1, "symbols": [symbol("GOOD.m"), bad]},
    )
    assert refused.status_code == 422, refused.text
    names = [s["name"] for s in client.get(f"{base}/symbols", headers=auth_headers).json()["items"]]
    assert "GOOD.m" not in names and len(names) == 3


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("XAUUSD.m", "XAUUSD"),
        ("EURUSD", "EURUSD"),
        ("eurusd.pro", "EURUSD"),
        ("EURUSD-ECN", "EURUSD"),
        ("GER40.cash", "GER40"),
        ("USDJPY_i", "USDJPY"),
        ("#US500", "US500"),  # a leading mark is skipped
        ("BTC/USD", "BTC"),
        ("...", "..."),  # nothing to keep: the name itself
    ],
)
def test_base_name_is_cut_at_the_first_character_that_is_not_a_letter_or_digit(name, expected):
    assert clean.base_name(name) == expected


def test_settings_are_stored_exactly_and_shown_as_strings(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    gold = client.get(f"{base}/symbols/XAUUSD.m", headers=auth_headers).json()
    assert gold["name"] == "XAUUSD.m" and gold["base_name"] == "XAUUSD"
    assert gold["digits"] == 2 and gold["point"] == "0.01" and gold["contract_size"] == "100000"
    assert gold["tick_value"] == "1" and gold["volume_step"] == "0.01"
    assert gold["swap_long"] == "-6.5" and gold["group"] == "Forex" and gold["active"] is True
    assert gold["sessions"]["mon"] == [["00:00", "24:00"]] and gold["sessions"]["sat"] == []
    assert gold["trade_mode"] == 4 and isinstance(gold["point"], str)
    assert client.get(f"{base}/symbols/NOPE.m", headers=auth_headers).status_code == 404


def test_symbols_are_searched_and_grouped_without_the_text_becoming_a_query(client, auth_headers):
    bridge, base = _setup(client, auth_headers)
    bridge.symbols = [
        symbol("XAUUSD.m", path="Metals\\XAUUSD.m", digits=2, description="Gold vs US Dollar"),
        symbol("EURUSD.m", path="Forex\\Majors\\EURUSD.m"),
        symbol("GBPUSD.m", path="Forex\\Majors\\GBPUSD.m"),
        symbol("NZDCAD.m", path="Forex\\Minors\\NZDCAD.m"),
        symbol("100%_X", path="Odd\\100%_X", description="<b>'; DROP TABLE mt5_symbols; --"),
    ]
    bridge.cycle()

    def names(**params):
        got = client.get(f"{base}/symbols", params=params, headers=auth_headers).json()
        return [s["name"] for s in got["items"]]

    assert names(search="xau") == ["XAUUSD.m"]
    assert names(search="gold") == ["XAUUSD.m"]
    assert names(search="usd") == ["EURUSD.m", "GBPUSD.m", "XAUUSD.m"]
    assert names(group="forex") == ["EURUSD.m", "GBPUSD.m", "NZDCAD.m"]
    assert names(group="Forex\\Majors") == ["EURUSD.m", "GBPUSD.m"]
    assert names(group="Metals", search="eur") == []
    assert names(search="%") == ["100%_X"]  # a literal percent sign, not "everything"
    assert names(search="_") == ["100%_X"]
    odd = client.get(f"{base}/symbols/100%25_X", headers=auth_headers).json()
    assert odd["description"] == "<b>'; DROP TABLE mt5_symbols; --"  # kept as plain text
    assert len(names()) == 5


def test_symbols_are_asked_for_on_first_connect_when_the_account_changes_and_once_a_day(
    client, auth_headers, db
):
    bridge, base = _setup(client, auth_headers)
    assert bridge.check_in().json()["want"]["symbols"] is True
    assert bridge.check_in().json()["want"]["symbols"] is False  # asked a moment ago
    row = db.scalars(select(Mt5Connection)).one()
    now = now_utc()
    assert symbols.wants_symbols(row, now) is False
    assert symbols.wants_symbols(row, now + timedelta(seconds=21)) is True  # an unanswered ask
    assert all(r.status_code == 200 for r in bridge.send_symbols())
    db.refresh(row)
    assert symbols.wants_symbols(row, now_utc() + timedelta(hours=23)) is False
    assert symbols.wants_symbols(row, now_utc() + timedelta(hours=25)) is True


def test_another_account_is_refused_and_nothing_is_deleted(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    bridge.deals = [deal(1), deal(2)]
    assert all(r.status_code == 200 for r in bridge.send_deals())
    client.put(f"{base}/watch", json={"symbols": ["EURUSD.m"]}, headers=auth_headers)
    bridge.positions = [position(7)]
    start, end = "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    bridge.cycle()
    bars = _candles(client, auth_headers, base, "EURUSD.m", "M5")["items"]
    assert bars
    before = _shown(client, auth_headers, base)

    stranger = FakeBridge(client, bridge.token)
    stranger.login = "60000001"  # another account on the same connection
    refused = stranger.check_in()
    assert refused.status_code == 409, refused.text
    error = refused.json()["error"]
    assert error["code"] == "MT5_ACCOUNT_MISMATCH"
    assert error["message"] == (
        "this connection belongs to account 51234567 on VantageInternational-Demo; "
        "create a new connection"
    )
    other_server = FakeBridge(client, bridge.token)
    other_server.server = "SomeoneElse-Live"  # the same login on another server is another account
    assert other_server.check_in().status_code == 409

    after = _shown(client, auth_headers, base)
    assert after == before  # not even last_seen_at moved
    assert (
        client.get(f"{base}/symbols", params={"active": "true"}, headers=auth_headers).json()[
            "total"
        ]
        == 3
    )
    assert client.get(f"{base}/deals", headers=auth_headers).json()["total"] == 2
    assert _candles(client, auth_headers, base, "EURUSD.m", "M5")["items"] == bars
    assert client.get(f"{base}/watch", headers=auth_headers).json()["symbols"] == ["EURUSD.m"]
    assert [
        p["ticket"] for p in client.get(f"{base}/positions", headers=auth_headers).json()["items"]
    ] == [7]
    assert db.scalar(select(func.count(Candle.id))) == len(bars)
    assert bridge.check_in().status_code == 200  # the bound account still checks in

    assert client.delete(base, headers=auth_headers).status_code == 204  # the one way to remove it
    assert db.scalar(select(func.count(Mt5Deal.id))) == 0


# ------------------------------------------------------------------ watch list and quotes


def test_the_watch_list_takes_at_most_30_existing_active_symbols(client, auth_headers):
    bridge, base = _setup(client, auth_headers)
    bridge.symbols = [symbol(f"W{i:02d}.m") for i in range(40)] + [symbol("EURUSD.m")]
    bridge.cycle()
    names = [f"W{i:02d}.m" for i in range(30)]
    saved = client.put(f"{base}/watch", json={"symbols": names}, headers=auth_headers)
    assert saved.status_code == 200 and saved.json()["symbols"] == names
    assert client.get(f"{base}/watch", headers=auth_headers).json()["symbols"] == names
    assert _shown(client, auth_headers, base)["watch_count"] == 30

    over = client.put(f"{base}/watch", json={"symbols": [*names, "W30.m"]}, headers=auth_headers)
    assert over.status_code == 422 and "at most 30" in over.json()["error"]["message"]
    unknown = client.put(
        f"{base}/watch", json={"symbols": ["EURUSD.m", "NOPE"]}, headers=auth_headers
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["details"]["unknown"] == ["NOPE"]
    assert client.get(f"{base}/watch", headers=auth_headers).json()["symbols"] == names  # kept

    gone = [s for s in bridge.symbols if s["name"] != "W05.m"]
    assert all(r.status_code == 200 for r in bridge.send_symbols(gone))
    inactive = client.put(f"{base}/watch", json={"symbols": ["W05.m"]}, headers=auth_headers)
    assert inactive.status_code == 422
    after = client.get(f"{base}/watch", headers=auth_headers).json()["symbols"]
    assert "W05.m" not in after and len(after) == 29  # dropped when the symbol went inactive
    assert _shown(client, auth_headers, base)["watch_count"] == 29


def test_a_watch_list_keeps_its_order_and_drops_repeats(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    saved = client.put(
        f"{base}/watch",
        json={"symbols": ["USDJPY.m", "XAUUSD.m", "USDJPY.m", "EURUSD.m"]},
        headers=auth_headers,
    )
    assert saved.json()["symbols"] == ["USDJPY.m", "XAUUSD.m", "EURUSD.m"]
    assert (
        client.put(f"{base}/watch", json={"symbols": []}, headers=auth_headers).status_code == 200
    )
    assert client.get(f"{base}/watch", headers=auth_headers).json()["symbols"] == []


def test_quotes_arrive_for_watched_symbols_only_with_their_age(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    client.put(
        f"{base}/watch",
        json={"symbols": ["XAUUSD.m", "EURUSD.m", "USDJPY.m"]},
        headers=auth_headers,
    )
    reply = bridge.check_in().json()["want"]
    assert reply["watch"] == ["XAUUSD.m", "EURUSD.m", "USDJPY.m"]
    before = client.get(f"{base}/quotes", headers=auth_headers).json()["items"]
    assert [q["symbol"] for q in before] == reply["watch"]
    assert all(q["bid"] is None and q["age_ms"] is None for q in before)  # none seen yet

    now_ms = bridge.now_ms() + bridge.offset * 1000  # ticks carry broker server time
    bridge.tick("XAUUSD.m", "2650.12", "2650.47", 2, now_ms - 2500)
    bridge.tick("EURUSD.m", "1.08012", "1.08020", 5, now_ms)
    bridge.tick("GBPUSD.m", "1.27000", "1.27010", 5, now_ms)  # not watched
    bridge.watch = ["XAUUSD.m", "EURUSD.m", "GBPUSD.m"]  # a stale list on the terminal side
    assert bridge.check_in().status_code == 200
    got = client.get(f"{base}/quotes", headers=auth_headers).json()["items"]
    assert [q["symbol"] for q in got] == ["XAUUSD.m", "EURUSD.m", "USDJPY.m"]
    gold, euro, yen = got
    assert gold["bid"] == "2650.12" and gold["ask"] == "2650.47" and gold["digits"] == 2
    assert 2500 <= gold["age_ms"] < 60_000 and euro["age_ms"] < 60_000
    assert yen["bid"] is None  # watched, still no price
    assert "GBPUSD.m" not in str(got)

    bridge.watch = ["EURUSD.m"]
    assert bridge.check_in().status_code == 200  # the check-in replaces the quotes
    after = client.get(f"{base}/quotes", headers=auth_headers).json()["items"]
    assert after[0]["bid"] is None and after[1]["bid"] == "1.08012"


def test_a_malformed_quote_in_the_list_refuses_the_whole_check_in(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    bridge.tick("EURUSD.m", "1.08012", "1.08020")
    bad = {**bridge.ticks["EURUSD.m"], "bid": 1.08012}
    refused = client.post(CHECK_IN, json=bridge.body(quotes=[bad], positions=[position(1)]))
    assert refused.status_code == 422
    assert client.get(f"{base}/positions", headers=auth_headers).json()["items"] == []


# ------------------------------------------------------------------ positions and orders


def test_positions_and_orders_are_full_snapshots(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    bridge.positions = [position(11), position(12, "XAUUSD.m", side="sell", volume="0.02")]
    bridge.orders = [pending(21), pending(22, type="sell_stop", expiration=1795860000000)]
    assert bridge.check_in().status_code == 200
    got = client.get(f"{base}/positions", headers=auth_headers).json()
    assert [p["ticket"] for p in got["items"]] == [11, 12] and got["updated_at"] is not None
    assert got["items"][1]["side"] == "sell" and got["items"][1]["volume"] == "0.02"
    assert got["items"][0]["price_open"] == "1.08000" and got["items"][0]["comment"] == "by hand"
    placed = client.get(f"{base}/orders", headers=auth_headers).json()["items"]
    assert [o["ticket"] for o in placed] == [21, 22] and placed[1]["type"] == "sell_stop"

    bridge.positions = [position(12, "XAUUSD.m", side="sell", volume="0.02", profit="-3.50")]
    bridge.orders = [pending(22, type="sell_stop")]
    assert bridge.check_in().status_code == 200  # 11 and 21 are not in the body: closed
    got = client.get(f"{base}/positions", headers=auth_headers).json()["items"]
    assert [(p["ticket"], p["profit"]) for p in got] == [(12, "-3.50")]
    assert [
        o["ticket"] for o in client.get(f"{base}/orders", headers=auth_headers).json()["items"]
    ] == [22]

    bridge.positions, bridge.orders = [], []
    assert bridge.check_in().status_code == 200
    assert client.get(f"{base}/positions", headers=auth_headers).json()["items"] == []
    assert client.get(f"{base}/orders", headers=auth_headers).json()["items"] == []


def test_a_bridge_that_leaves_positions_out_changes_nothing(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    bridge.positions = [position(11)]
    assert bridge.check_in().status_code == 200
    body = bridge.body()
    for part in ("positions", "orders", "quotes", "server_utc_offset_seconds"):
        del body[part]
    assert client.post(CHECK_IN, json=body).status_code == 200  # version 0.1.0 style
    assert [
        p["ticket"] for p in client.get(f"{base}/positions", headers=auth_headers).json()["items"]
    ] == [11]
    assert _shown(client, auth_headers, base)["server_utc_offset_seconds"] == 7200


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("volume", 0.1),  # a float
        ("volume", "0"),
        ("profit", "NaN"),
        ("side", "long"),
        ("ticket", "7"),
        ("ticket", -1),
        ("symbol", ""),
        ("price_open", None),
    ],
)
def test_a_malformed_position_is_refused_and_the_old_snapshot_stays(
    client, auth_headers, change, value
):
    bridge, base = _synced(client, auth_headers)
    bridge.positions = [position(11)]
    assert bridge.check_in().status_code == 200
    refused = client.post(CHECK_IN, json=bridge.body(positions=[{**position(12), change: value}]))
    assert refused.status_code == 422, refused.text
    kept = client.get(f"{base}/positions", headers=auth_headers).json()["items"]
    assert [p["ticket"] for p in kept] == [11]


def test_a_pending_order_needs_a_known_type_and_the_same_ticket_twice_is_refused(
    client, auth_headers
):
    bridge, base = _synced(client, auth_headers)
    assert (
        client.post(CHECK_IN, json=bridge.body(orders=[pending(1, type="market")])).status_code
        == 422
    )
    assert (
        client.post(CHECK_IN, json=bridge.body(orders=[pending(1), pending(1)])).status_code == 422
    )
    assert (
        client.post(CHECK_IN, json=bridge.body(positions=[position(1), position(1)])).status_code
        == 422
    )


def test_check_in_lists_have_size_limits(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    quote = {"symbol": "A", "bid": "1", "ask": "1", "time_msc": 1, "digits": 0}
    assert client.post(CHECK_IN, json=bridge.body(quotes=[quote] * 31)).status_code == 422
    assert (
        client.post(CHECK_IN, json=bridge.body(positions=[position(1)] * 1001)).status_code == 422
    )
    assert client.post(CHECK_IN, json=bridge.body(orders=[pending(1)] * 1001)).status_code == 422
    assert (
        client.post(CHECK_IN, json=bridge.body(server_utc_offset_seconds=99999)).status_code == 422
    )
    assert (
        client.post(CHECK_IN, json=bridge.body(server_utc_offset_seconds="7200")).status_code == 422
    )
    assert (
        client.post(CHECK_IN, json=bridge.body(server_utc_offset_seconds=-7200)).status_code == 200
    )


# ------------------------------------------------------------------ deals


def test_deals_are_stored_once_per_ticket_and_never_changed(client, auth_headers, monkeypatch):
    bridge, base = _synced(client, auth_headers)
    minute = 60_000
    bridge.deals = [
        deal(1, time_msc=1795850000000 + minute),
        deal(2, type="sell", entry="out", profit="12.34", time_msc=1795850000000 + 2 * minute),
        deal(3, time_msc=1795850000000 + 3 * minute),
    ]
    first = bridge.send_deals()
    assert first[0].json() == {"ok": True, "received": 3, "stored": 3}
    again = bridge.send_deals()
    assert again[0].json()["stored"] == 0
    changed = bridge.send_deals(
        deals=[deal(2, profit="999.00"), deal(4, time_msc=1795850000000 + 4 * minute)]
    )
    assert changed[0].json() == {"ok": True, "received": 2, "stored": 1}

    got = client.get(f"{base}/deals", headers=auth_headers).json()
    assert got["total"] == 4
    assert [d["ticket"] for d in got["items"]] == [4, 3, 2, 1]  # newest first
    assert next(d for d in got["items"] if d["ticket"] == 2)["profit"] == "12.34"
    one = got["items"][2]
    assert one["type"] == "sell" and one["entry"] == "out" and one["order"] == 1002
    assert one["commission"] == "-0.7"
    page = client.get(
        f"{base}/deals", params={"limit": 2, "offset": 1}, headers=auth_headers
    ).json()
    assert [d["ticket"] for d in page["items"]] == [3, 2] and page["total"] == 4

    start = datetime.fromtimestamp(1795850000 + 2 * 60, UTC).isoformat()
    window = client.get(f"{base}/deals", params={"from": start}, headers=auth_headers).json()
    assert [d["ticket"] for d in window["items"]] == [4, 3, 2]
    ends = client.get(f"{base}/deals", params={"to": start}, headers=auth_headers).json()
    assert [d["ticket"] for d in ends["items"]] == [2, 1]
    backwards = client.get(
        f"{base}/deals",
        params={"from": "2026-02-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"},
        headers=auth_headers,
    )
    assert backwards.status_code == 422


def test_the_reply_asks_for_deals_only_when_the_bridge_total_differs_from_what_is_stored(
    client, auth_headers, db, monkeypatch
):
    bridge, base = _synced(client, auth_headers)
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None  # 0 reported, 0 stored
    bridge.deals = [deal(1), deal(2)]
    assert bridge.check_in().json()["want"]["deals_from_msc"] == 0  # 2 reported, none stored
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None  # asked; no repeat
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None
    assert all(r.status_code == 200 for r in bridge.send_deals())
    for _ in range(3):  # stored now equals reported: nothing is asked
        assert bridge.check_in().json()["want"]["deals_from_msc"] is None

    bridge.deals.append(deal(3))  # one new deal: asked from the last stored one
    assert bridge.check_in().json()["want"]["deals_from_msc"] == 1795850000002
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None
    assert all(r.status_code == 200 for r in bridge.send_deals(1795850000002))
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None

    bridge.deals.append(deal(4))  # the ask went unanswered: it is repeated after 5 minutes
    assert bridge.check_in().json()["want"]["deals_from_msc"] == 1795850000003
    assert bridge.check_in().json()["want"]["deals_from_msc"] is None
    row = db.scalars(select(Mt5Connection)).one()
    row.deals_asked_at = now_utc() - account_data.ASK_DEALS_AGAIN_AFTER - timedelta(seconds=1)
    db.commit()
    assert bridge.check_in().json()["want"]["deals_from_msc"] == 1795850000003
    assert _shown(client, auth_headers, base)["deals_total"] == 4


def test_a_check_in_without_a_deal_total_never_asks_for_deals(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    bridge.deals = [deal(1)]
    body = bridge.body()
    del body["deals_total"]  # an older bridge
    assert client.post(CHECK_IN, json=body).json()["want"]["deals_from_msc"] is None
    assert client.post(CHECK_IN, json=bridge.body(deals_total=-1)).status_code == 422
    assert client.post(CHECK_IN, json=bridge.body(deals_total="4")).status_code == 422


def test_deals_have_a_size_limit_and_are_checked(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    assert (
        client.post(
            DEALS, json={"token": bridge.token, "deals": [deal(i) for i in range(501)]}
        ).status_code
        == 422
    )
    for field, value in (
        ("entry", "sideways"),
        ("type", "gift"),
        ("profit", 1.5),
        ("price", "-1"),
        ("ticket", -5),
    ):
        refused = client.post(
            DEALS, json={"token": bridge.token, "deals": [deal(1), {**deal(2), field: value}]}
        )
        assert refused.status_code == 422, field
    assert client.get(f"{base}/deals", headers=auth_headers).json()["total"] == 0
    bridge.deals = [deal(i) for i in range(1, 501)]
    ok = bridge.send_deals()
    assert ok[0].json()["stored"] == 500
    balance = deal(900, symbol="", type="balance", price="0", volume="0", profit="10000.00")
    assert bridge.send_deals(deals=[balance])[0].status_code == 200


# ------------------------------------------------------------------ history


def test_a_history_request_is_handed_out_once_and_loaded_in_chunks(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    start, end = "2026-01-05T00:00:00Z", "2026-01-08T00:00:00Z"  # 3 days of M5: 864 bars
    made = _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    assert made["status"] == "queued" and made["bars_stored"] == 0 and made["error"] == ""
    handed = bridge.check_in().json()["want"]["history"]
    assert handed == [
        {
            "request_id": made["id"],
            "symbol": "EURUSD.m",
            "timeframe": "M5",
            "from": MONDAY,
            "to": epoch(2026, 1, 8),
        }
    ]
    assert _requests(client, auth_headers, base)[0]["status"] == "running"
    assert bridge.check_in().json()["want"]["history"] == []  # not given twice

    bars = make_bars("EURUSD.m", "M5", handed[0]["from"], handed[0]["to"], now=bridge.bars_now)
    assert len(bars) == 865
    sent = bridge.send_history(handed[0], bars)
    assert [r.json()["stored"] for r in sent] == [865]
    done = _requests(client, auth_headers, base)[0]
    assert done["status"] == "done" and done["bars_received"] == 865 == done["bars_stored"]
    assert done["chunks_received"] == 1

    got = _candles(client, auth_headers, base, "EURUSD.m", "M5")
    assert got["source"] == "fx_mt5" and got["price"] == "mid" and len(got["items"]) == 865
    assert got["items"][0]["time"] == "2026-01-05T00:00:00+00:00"
    assert got["items"][-1]["time"] == "2026-01-08T00:00:00+00:00"


def test_a_longer_load_comes_in_chunks_and_a_repeated_chunk_is_ignored(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    made = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-09T12:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    bars = make_bars("EURUSD.m", "M5", request["from"], request["to"], now=bridge.bars_now)
    assert len(bars) == 1297

    def post(chunk, piece, done):
        return client.post(
            HISTORY,
            json={
                "token": bridge.token,
                "request_id": made["id"],
                "chunk": chunk,
                "done": done,
                "bars": piece,
            },
        )

    assert post(0, bars[:1001], False).status_code == 422  # more than 1000 bars in a chunk
    row = _requests(client, auth_headers, base)[0]
    assert (
        row["status"] == "running" and row["chunks_received"] == 0
    )  # a refused size changes nothing
    assert post(0, bars[:1000], False).json()["stored"] == 1000
    replay = post(0, bars[:1000], False)
    assert replay.status_code == 200 and replay.json() == {
        "ok": True,
        "stored": 0,
        "replayed": True,
    }
    assert post(1, bars[1000:], True).json()["stored"] == 297
    row = _requests(client, auth_headers, base)[0]
    assert row["chunks_received"] == 2 and row["status"] == "done"
    assert row["bars_received"] == row["bars_stored"] == 1297
    late = post(2, [], True)
    assert late.status_code == 422 and "done" in late.json()["error"]["message"]


def test_a_chunk_out_of_order_fails_the_request(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    made = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    bridge.check_in()
    skipped = client.post(
        HISTORY,
        json={
            "token": bridge.token,
            "request_id": made["id"],
            "chunk": 2,
            "done": False,
            "bars": [],
        },
    )
    assert skipped.status_code == 422
    row = _requests(client, auth_headers, base)[0]
    assert row["status"] == "failed" and "in order" in row["error"]
    assert _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )


def test_loading_the_same_range_twice_adds_nothing_and_changes_nothing(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    start, end = "2026-01-05T00:00:00Z", "2026-01-05T08:00:00Z"
    _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    bridge.cycle()
    first = _candles(client, auth_headers, base, "EURUSD.m", "M5")["items"]
    assert len(first) == 97

    second = _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    request = bridge.check_in().json()["want"]["history"][0]
    different = make_bars("EURUSD.m", "M5", request["from"], request["to"], now=bridge.bars_now)
    for bar in different:  # the terminal now reports other prices for the same times
        bar["close"] = "9.99999"
        bar["high"] = "9.99999"
    sent = bridge.send_history(request, different)
    assert sent[0].json()["stored"] == 0 and sent[0].json()["received"] == 97
    done = next(r for r in _requests(client, auth_headers, base) if r["id"] == second["id"])
    assert done["status"] == "done" and done["bars_received"] == 97 and done["bars_stored"] == 0

    assert _candles(client, auth_headers, base, "EURUSD.m", "M5")["items"] == first
    assert db.scalar(select(func.count(Candle.id))) == 97

    overlap = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T07:00:00Z", "2026-01-05T09:00:00Z"
    )
    bridge.cycle()
    row = next(r for r in _requests(client, auth_headers, base) if r["id"] == overlap["id"])
    assert row["bars_received"] == 25 and row["bars_stored"] == 12  # only the new ones
    assert db.scalar(select(func.count(Candle.id))) == 109


def test_a_bar_that_is_still_forming_is_refused_and_nothing_from_its_chunk_is_stored(
    client, auth_headers, db
):
    bridge, base = _synced(client, auth_headers)
    now = int(datetime.now(UTC).timestamp())
    forming = now - now % 300
    start = datetime.fromtimestamp(forming - 900, UTC).isoformat()
    end = datetime.fromtimestamp(forming + 300, UTC).isoformat()
    made = _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    request = bridge.check_in().json()["want"]["history"][0]
    bars = make_bars("EURUSD.m", "M5", forming - 900, forming - 300, now=now)  # closed ones
    assert len(bars) == 3
    open_bar = make_bars("EURUSD.m", "M5", forming, forming, now=forming + 999)[0]
    refused = bridge.send_history(request, [*bars, open_bar])
    assert (
        refused[0].status_code == 422 and "still forming" in refused[0].json()["error"]["message"]
    )
    row = _requests(client, auth_headers, base)[0]
    assert row["id"] == made["id"] and row["status"] == "failed" and "still forming" in row["error"]
    assert db.scalar(select(func.count(Candle.id))) == 0

    _request(client, auth_headers, base, "EURUSD.m", "M5", start, end)
    request = bridge.check_in().json()["want"]["history"][0]
    ok = bridge.send_history(request, bars)  # the closed bars alone are taken
    assert ok[0].status_code == 200 and db.scalar(select(func.count(Candle.id))) == 3


def test_a_bar_in_the_future_or_outside_the_range_is_refused(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "D1", "2026-01-05T00:00:00Z", "2026-01-09T00:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    outside = make_bars("EURUSD.m", "D1", MONDAY - 86400, MONDAY - 86400, now=bridge.bars_now)
    assert bridge.send_history(request, outside)[0].status_code == 422
    assert _requests(client, auth_headers, base)[0]["status"] == "failed"
    _request(
        client, auth_headers, base, "EURUSD.m", "D1", "2036-01-05T00:00:00Z", "2036-01-09T00:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    future = make_bars(
        "EURUSD.m", "D1", epoch(2036, 1, 5), epoch(2036, 1, 5), now=epoch(2037, 1, 1)
    )
    assert bridge.send_history(request, future)[0].status_code == 422
    assert db.scalar(select(func.count(Candle.id))) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"high": "1.0"},  # below the open and close
        {"low": "9.0"},  # above them
        {"open": 1.1},  # a float
        {"close": "0"},
        {"spread": -1},
        {"spread": 1.5},
        {"tick_volume": -1},
        {"time": "now"},
    ],
)
def test_a_malformed_bar_fails_the_request_and_stores_nothing(client, auth_headers, db, change):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    bars = make_bars("EURUSD.m", "M5", request["from"], request["to"], now=bridge.bars_now)
    bars[3] = {**bars[3], **change}
    assert bridge.send_history(request, bars)[0].status_code == 422
    assert db.scalar(select(func.count(Candle.id))) == 0


def test_bars_are_stored_as_mid_prices_with_the_spread_in_decimal(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "H1", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    bar = {
        "time": MONDAY,
        "open": "1.10000",
        "high": "1.10050",
        "low": "1.09980",
        "close": "1.10020",
        "tick_volume": 321,
        "spread": 15,
    }
    assert bridge.send_history(request, [bar])[0].status_code == 200
    stored = db.scalars(select(Candle)).one()
    assert isinstance(stored.open, Decimal) and isinstance(stored.spread, Decimal)
    # mid = bid + spread * point / 2 = bid + 15 * 0.00001 / 2 = bid + 0.000075
    assert (stored.open, stored.high, stored.low, stored.close) == (
        Decimal("1.100075"),
        Decimal("1.100575"),
        Decimal("1.099875"),
        Decimal("1.100275"),
    )
    assert stored.spread == Decimal("0.00015") and stored.volume == Decimal("321")
    assert stored.timeframe == "60m"
    api = _candles(client, auth_headers, base, "EURUSD.m", "H1")["items"][0]
    assert api == {
        "time": "2026-01-05T00:00:00+00:00",
        "open": "1.100075",
        "high": "1.100575",
        "low": "1.099875",
        "close": "1.100275",
        "volume": "321",
        "spread": "0.00015",
    }

    _request(
        client, auth_headers, base, "XAUUSD.m", "D1", "2026-01-05T00:00:00Z", "2026-01-06T00:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][0]
    gold = {
        **bar,
        "open": "2650.12",
        "high": "2660.00",
        "low": "2640.50",
        "close": "2655.10",
        "spread": 35,
    }
    assert bridge.send_history(request, [gold])[0].status_code == 200
    day = _candles(client, auth_headers, base, "XAUUSD.m", "D1")["items"][0]
    assert (day["open"], day["close"], day["spread"]) == ("2650.295", "2655.275", "0.35")


@pytest.mark.parametrize(
    ("bid", "spread", "point", "mid"),
    [
        ("1.0000000", 5, "0.000001", "1.000003"),  # 1.0000025 rounds half up
        ("1.0000004", 2, "0.000001", "1.000001"),
        ("2650.12", 35, "0.01", "2650.295"),
        ("150.123", 12, "0.001", "150.129"),
        ("1.10000", 0, "0.00001", "1.1"),
    ],
)
def test_mid_price_is_exact_decimal_arithmetic(bid, spread, point, mid):
    assert history.mid_price(Decimal(bid), spread, Decimal(point)) == Decimal(mid)


def test_timeframes_map_to_the_candle_store(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    for name, stored in (
        ("M1", "1m"),
        ("M5", "5m"),
        ("M15", "15m"),
        ("M30", "30m"),
        ("H1", "60m"),
        ("H4", "240m"),
        ("D1", "1d"),
    ):
        assert history.TIMEFRAMES[name][0] == stored
        _request(
            client,
            auth_headers,
            base,
            "EURUSD.m",
            name,
            "2026-01-05T00:00:00Z",
            "2026-01-06T00:00:00Z",
        )
        bridge.cycle()
        assert _candles(client, auth_headers, base, "EURUSD.m", name)["items"], name
    assert set(db.scalars(select(Candle.timeframe))) == {
        "1m",
        "5m",
        "15m",
        "30m",
        "60m",
        "240m",
        "1d",
    }
    bad = client.post(
        f"{base}/history-requests",
        json={
            "symbol": "EURUSD.m",
            "timeframe": "W1",
            "from": "2026-01-05T00:00:00Z",
            "to": "2026-01-06T00:00:00Z",
        },
        headers=auth_headers,
    )
    assert bad.status_code == 422


def test_requests_have_limits(client, auth_headers):
    bridge, base = _synced(client, auth_headers)

    def ask(symbol_name, timeframe, start, end):
        return client.post(
            f"{base}/history-requests",
            json={"symbol": symbol_name, "timeframe": timeframe, "from": start, "to": end},
            headers=auth_headers,
        )

    assert (
        ask("EURUSD.m", "M1", "2026-01-01T00:00:00Z", "2026-05-20T00:00:00Z").status_code == 422
    )  # > 200,000
    assert ask("NOPE.m", "M5", "2026-01-05T00:00:00Z", "2026-01-06T00:00:00Z").status_code == 422
    assert ask("EURUSD.m", "M5", "2026-01-06T00:00:00Z", "2026-01-05T00:00:00Z").status_code == 422
    naive = ask("EURUSD.m", "M5", "2026-01-05T00:00:00", "2026-01-06T00:00:00")
    assert naive.status_code == 422  # a time needs its zone
    fits = ask("EURUSD.m", "M1", "2026-01-01T00:00:00Z", "2026-05-10T00:00:00Z")
    assert fits.status_code == 201  # 129 days = 185,760 bars
    busy = ask("XAUUSD.m", "D1", "2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "MT5_HISTORY_BUSY"
    assert len(_requests(client, auth_headers, base)) == 1


def test_a_request_that_does_not_finish_within_5_minutes_expires(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    made = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T02:00:00Z"
    )
    request = bridge.check_in().json()["want"]["history"][
        0
    ]  # handed out, then the bridge goes quiet
    assert _requests(client, auth_headers, base)[0]["status"] == "running"
    db.execute(
        update(Mt5HistoryRequest).values(created_at=now_utc() - timedelta(minutes=4, seconds=50))
    )
    db.commit()
    assert _requests(client, auth_headers, base)[0]["status"] == "running"
    db.execute(
        update(Mt5HistoryRequest).values(created_at=now_utc() - timedelta(minutes=5, seconds=1))
    )
    db.commit()

    late = bridge.send_history(request)
    assert late[0].status_code == 422 and "expired" in late[0].json()["error"]["message"]
    listed = _requests(client, auth_headers, base)[0]
    assert listed["id"] == made["id"] and listed["status"] == "expired"
    assert "5 minutes" in listed["error"]
    assert db.scalar(select(func.count(Candle.id))) == 0
    again = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T02:00:00Z"
    )
    assert again["status"] == "queued"  # the connection is free again


def test_a_queued_request_that_is_never_collected_expires_too(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T02:00:00Z"
    )
    db.execute(update(Mt5HistoryRequest).values(created_at=now_utc() - timedelta(minutes=6)))
    db.commit()
    assert bridge.check_in().json()["want"]["history"] == []
    assert _requests(client, auth_headers, base)[0]["status"] == "expired"


def test_history_for_another_connection_or_an_unknown_request_is_refused(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    other, other_base = _setup(client, auth_headers, "second")
    other.cycle()
    made = _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    bridge.check_in()
    theirs = client.post(
        HISTORY,
        json={"token": other.token, "request_id": made["id"], "chunk": 0, "done": True, "bars": []},
    )
    assert theirs.status_code == 422  # a request belongs to one connection
    nothing = client.post(
        HISTORY,
        json={"token": bridge.token, "request_id": "nope", "chunk": 0, "done": True, "bars": []},
    )
    assert nothing.status_code == 422
    assert _requests(client, auth_headers, base)[0]["status"] == "running"


def test_two_connections_never_mix_their_bars(client, auth_headers, db):
    one, base_one = _synced(client, auth_headers)
    two, base_two = _setup(client, auth_headers, "JustMarkets live look")
    two.cycle()
    for bridge, base, shift in ((one, base_one, "0"), (two, base_two, "0.5")):
        _request(
            client,
            auth_headers,
            base,
            "EURUSD.m",
            "M5",
            "2026-01-05T00:00:00Z",
            "2026-01-05T01:00:00Z",
        )
        request = bridge.check_in().json()["want"]["history"][0]
        bars = make_bars("EURUSD.m", "M5", request["from"], request["to"], now=bridge.bars_now)
        for bar in bars:
            bar["open"] = format(Decimal(bar["open"]) + Decimal(shift), "f")
            bar["high"] = format(Decimal(bar["high"]) + Decimal(shift), "f")
            bar["low"] = format(Decimal(bar["low"]) + Decimal(shift), "f")
            bar["close"] = format(Decimal(bar["close"]) + Decimal(shift), "f")
        assert bridge.send_history(request, bars)[0].status_code == 200
    first = _candles(client, auth_headers, base_one, "EURUSD.m", "M5")["items"]
    second = _candles(client, auth_headers, base_two, "EURUSD.m", "M5")["items"]
    assert len(first) == len(second) == 13
    assert Decimal(second[0]["open"]) - Decimal(first[0]["open"]) == Decimal("0.5")
    assert db.scalar(select(func.count(Instrument.id)).where(Instrument.exchange == "MT5")) == 2
    assert db.scalar(select(func.count(Candle.id))) == 26


def test_broker_bars_never_get_synthetic_history_and_stay_out_of_other_lists(
    client, auth_headers, db
):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    bridge.cycle()
    series = db.scalars(select(Instrument).where(Instrument.exchange == "MT5")).one()
    assert series.data_source == "fx_mt5" and series.symbol == "EURUSD.m"
    assert series.instrument_token == base.rsplit("/", 1)[1]
    listed = client.get("/api/v1/instruments", headers=auth_headers).json()
    assert all(i["exchange"] != "MT5" for i in listed)
    # asking the general candle route for another timeframe does not generate synthetic bars
    got = client.get(
        "/api/v1/candles",
        params={"instrument_id": series.id, "timeframe": "1d"},
        headers=auth_headers,
    )
    assert got.status_code == 200 and got.json() == []
    assert set(db.scalars(select(Candle.timeframe))) == {"5m"}
    # and no other source may write to the series
    for adapter in ("fx_csv", "fx_synthetic", "csv", "synthetic"):
        assert "MT5" in (fx_refusal(series, adapter) or "")
    assert fx_refusal(series, "fx_mt5") is None


def _indicator(client, headers, base, name, **params):
    return client.get(
        f"{base}/indicators",
        params={"symbol": "EURUSD.m", "timeframe": "M5", "name": name, **params},
        headers=headers,
    )


def test_every_indicator_runs_on_stored_mt5_bars_and_never_reads_past_to(client, auth_headers):
    bridge, base = _synced(client, auth_headers)
    _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T08:00:00Z"
    )
    bridge.cycle()
    bars = _candles(client, auth_headers, base, "EURUSD.m", "M5")["items"]
    assert len(bars) == 97
    cases = {
        "EMA": ({"period": 5}, ["value"]),
        "SMA": ({"period": 5}, ["value"]),
        "RSI": ({"period": 5}, ["value"]),
        "ATR": ({"period": 5}, ["value"]),
        "MACD": ({"fast": 3, "slow": 6, "signal": 3}, ["macd", "signal", "histogram"]),
        "VWAP": ({}, ["value"]),
        "BBANDS": ({"period": 5, "mult": 2}, ["middle", "upper", "lower"]),
        "STOCH": ({"period": 5, "smooth": 3, "signal": 3}, ["k", "d"]),
        "SUPERTREND": ({"period": 5, "mult": 2}, ["value", "direction"]),
    }
    cut = bars[40]["time"]
    for name, (params, keys) in cases.items():
        full = _indicator(client, auth_headers, base, name, **params)
        assert full.status_code == 200, (name, full.text)
        body = full.json()
        assert set(body["series"]) == set(keys) and body["name"] == name
        assert all(len(column) == 97 for column in body["series"].values())
        assert [row[0] for row in body["series"][keys[0]]] == [b["time"] for b in bars]
        assert any(row[1] is not None for column in body["series"].values() for row in column)
        # a replay position: nothing after `to` is read, and earlier values do not change
        part = _indicator(client, auth_headers, base, name, to=cut, **params).json()
        for key in keys:
            assert part["series"][key] == body["series"][key][:41], (name, key)
            assert part["series"][key][-1][0] == cut


def test_an_mt5_indicator_refuses_bad_input_and_another_users_connection(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    assert _indicator(client, auth_headers, base, "NOPE").status_code == 422
    assert _indicator(client, auth_headers, base, "MACD", fast=26, slow=12).status_code == 422
    assert _indicator(client, auth_headers, base, "BBANDS", mult=11).status_code == 422
    nothing = _indicator(client, auth_headers, base, "EMA", period=5)
    assert nothing.status_code == 200 and nothing.json()["series"]["value"] == []  # no bars yet
    unknown = client.get(
        f"{base}/indicators",
        params={"symbol": "NOPE.m", "timeframe": "M5", "name": "EMA"},
        headers=auth_headers,
    )
    assert unknown.status_code == 404
    assert _indicator(client, _other_user(db), base, "EMA").status_code == 404


# ------------------------------------------------------------------ who may see what


ROUTES = [
    ("get", "/symbols", None),
    ("get", "/symbols/EURUSD.m", None),
    ("get", "/watch", None),
    ("put", "/watch", {"symbols": ["EURUSD.m"]}),
    ("get", "/quotes", None),
    ("get", "/positions", None),
    ("get", "/orders", None),
    ("get", "/deals", None),
    ("get", "/history-requests", None),
    (
        "post",
        "/history-requests",
        {
            "symbol": "EURUSD.m",
            "timeframe": "M5",
            "from": "2026-01-05T00:00:00Z",
            "to": "2026-01-05T01:00:00Z",
        },
    ),
    ("get", "/candles?symbol=EURUSD.m&timeframe=M5", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_another_users_connection_is_not_found(client, auth_headers, db, method, path, body):
    bridge, base = _synced(client, auth_headers)
    theirs = _other_user(db)
    own = getattr(client, method)(
        base + path, headers=auth_headers, **({"json": body} if body else {})
    )
    assert own.status_code in (200, 201), own.text
    answer = getattr(client, method)(
        base + path, headers=theirs, **({"json": body} if body else {})
    )
    assert answer.status_code == 404, answer.text
    assert answer.json()["error"]["code"] == "NOT_FOUND"
    assert getattr(client, method)(base + path, **({"json": body} if body else {})).status_code in (
        401,
        403,
    )
    assert client.get(f"{API}/connections", headers=theirs).json()["items"] == []


def test_deleting_a_connection_removes_everything_it_stored(client, auth_headers, db):
    bridge, base = _synced(client, auth_headers)
    client.put(f"{base}/watch", json={"symbols": ["EURUSD.m"]}, headers=auth_headers)
    bridge.deals = [deal(1)]
    assert bridge.send_deals()[0].status_code == 200
    _request(
        client, auth_headers, base, "EURUSD.m", "M5", "2026-01-05T00:00:00Z", "2026-01-05T01:00:00Z"
    )
    bridge.cycle()
    assert db.scalar(select(func.count(Mt5Deal.id))) == 1
    assert db.scalar(select(func.count(Candle.id))) > 0
    assert client.delete(base, headers=auth_headers).status_code == 204
    for model in (Mt5Symbol, Mt5Deal, Mt5HistoryRequest, Candle, Instrument):
        assert db.scalar(select(func.count(model.id))) == 0, model
    assert bridge.check_in().status_code == 401


# ------------------------------------------------------------------ safety


def test_a_real_account_reports_but_stays_flagged_and_orders_stay_off(client, auth_headers):
    made = client.post(
        f"{API}/connections", json={"label": "real one"}, headers=auth_headers
    ).json()
    bridge = FakeBridge(client, made["token"], trade_mode="real")
    bridge.positions = [position(5)]
    reply = bridge.cycle()
    assert reply["orders"] == [] and reply["want"]["symbols"] is True
    base = f"{API}/connections/{made['connection']['id']}"
    shown = client.get(f"{API}/connections", headers=auth_headers).json()["items"][0]
    assert shown["is_demo"] is False and shown["orders_allowed"] is False
    assert "not a demo account" in shown["orders_note"] and shown["symbols_count"] == 3
    assert client.get(f"{base}/positions", headers=auth_headers).json()["items"][0]["ticket"] == 5
    assert client.get(f"{base}/symbols", headers=auth_headers).json()["total"] == 3


def test_with_nothing_queued_the_reply_carries_no_order_and_the_bridge_uses_only_plain_ordersend(
    client, auth_headers
):
    """Step 2 (docs/29 section 12) allows OrderSend, behind the demo check and the trading input;
    the trade class, the async call and OrderCheck stay out, and trading is off by default."""
    bridge, base = _synced(client, auth_headers)
    reply = bridge.check_in().json()
    assert reply["orders"] == [] and set(reply["want"]) == {
        "symbols",
        "watch",
        "history",
        "deals_from_msc",
        "bars",
    }
    source = (Path(__file__).resolve().parents[2] / "mt5" / "AlgoBridge.mq5").read_text(
        encoding="utf-8"
    )
    for forbidden in ("OrderSendAsync", "CTrade", "Trade.mqh", "PositionClose", "OrderCheck"):
        assert forbidden not in source, forbidden
    assert "input bool   InpAllowTrading      = false;" in source
    refuse_demo = source.index("ACCOUNT_TRADE_MODE_DEMO", source.index("void CarryOut"))
    assert refuse_demo < source.index("SendTrade(action, name, side, volume", refuse_demo)


def test_the_token_never_reaches_a_log_line_in_any_call(client, auth_headers, caplog, monkeypatch):
    made = client.post(f"{API}/connections", json={"label": "logs"}, headers=auth_headers).json()
    bridge = FakeBridge(client, made["token"])
    base = f"{API}/connections/{made['connection']['id']}"
    stranger, short = "z" * 43, "tiny"
    with caplog.at_level(logging.DEBUG):
        bridge.deals = [deal(1)]
        bridge.positions = [position(1)]
        bridge.cycle()
        client.put(f"{base}/watch", json={"symbols": ["EURUSD.m"]}, headers=auth_headers)
        _request(
            client,
            auth_headers,
            base,
            "EURUSD.m",
            "M5",
            "2026-01-05T00:00:00Z",
            "2026-01-05T01:00:00Z",
        )
        bridge.cycle()
        for url in (SYMBOLS, HISTORY, DEALS):
            assert client.post(url, json={"token": stranger}).status_code == 422
        assert (
            client.post(
                SYMBOLS, json={"token": stranger, "chunk": 0, "chunks": 1, "symbols": []}
            ).status_code
            == 401
        )
        assert client.post(DEALS, json={"token": stranger, "deals": []}).status_code == 401
        assert (
            client.post(
                HISTORY,
                json={"token": stranger, "request_id": "x", "chunk": 0, "done": True, "bars": []},
            ).status_code
            == 401
        )
        assert client.post(DEALS, json={"token": short, "deals": []}).status_code == 422
        bad = client.post(
            SYMBOLS,
            json={"token": made["token"], "chunk": 0, "chunks": 1, "symbols": [{"name": ""}]},
        )
        assert bad.status_code == 422
        assert made["token"] not in bad.text  # the refusal does not repeat the token either
        for path in (
            "/symbols",
            "/watch",
            "/quotes",
            "/positions",
            "/orders",
            "/deals",
            "/history-requests",
        ):
            got = client.get(base + path, headers=auth_headers)
            assert made["token"] not in got.text
    assert made["token"] not in caplog.text and stranger not in caplog.text
