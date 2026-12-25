"""Trendline Breaker on broker bars (docs/29 section 14): the report's three result sets, the
chart overlay route, the real XAUUSD.m sample, and the built-in model in the strategy document."""

from __future__ import annotations

import csv
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.db.models import Candle, Mt5Connection, Mt5Symbol
from app.mt5 import history
from app.mt5 import tlb as tlb_module
from app.strategies.checks_v15 import SignalModelUnsupported, refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.trendline_breaker import TlbBar, TlbParams, run
from app.strategies.validator import validate_dsl
from tests.mt5_fake_bridge import FakeBridge, symbol
from tests.test_trendline_breaker import BASE, TICK, bars

D = Decimal
API = "/api/v1/mt5"
FIXTURE = Path(__file__).parent / "fixtures" / "tlb_xauusd_m1.csv"
L1 = TlbParams(swing_length=1, direction="long")


def sym(**over):
    base = dict(
        point=D("0.01"), tick_size=D("0.01"), tick_value=D("1"), digits=2, currency_profit="USD"
    )
    base.update(over)
    return Mt5Symbol(**base)


def spreads(n, value="0.2"):
    return [D(value)] * n


def run_base(rows, params=L1):
    series = bars(rows)
    return run(series, TICK, params), series


# ------------------------------------------------------------------ the real sample


def load_fixture():
    with FIXTURE.open() as handle:
        return [
            TlbBar(int(r["time"]), D(r["open"]), D(r["high"]), D(r["low"]), D(r["close"]))
            for r in csv.DictReader(handle)
        ]


def test_the_real_xauusd_m1_sample_gives_the_pinned_output():
    """3000 real XAUUSD.m M1 bars (bid prices, 2026-11-30 to 2026-12-03, two gaps for the weekend
    and a session break). The numbers below are the model's own output at the time of writing,
    pinned so that any change to the rules shows up; they are not checked against TradingView."""
    series = load_fixture()
    assert len(series) == 3000
    out = run(series, TICK, TlbParams())
    assert Counter(e.kind for e in out.events()) == {
        "break": 113,
        "dropped": 48,
        "entry": 34,
        "rejected": 26,
        "tp": 25,
        "sl": 9,
    }
    assert out.digest() == "c1626c8f297301f26bed9864398286ce151ded5999e80ab2c827045faf6d8ce4"
    last = [(e.index, e.kind, e.side) for e in out.events()[-3:]]
    assert last == [(2980, "break", "short"), (2982, "entry", "short"), (2983, "tp", "short")]
    assert out.trades[-1].exit_reason == "tp" and out.trades[-1].exit_price == out.trades[-1].target
    assert run(series, TICK, TlbParams()).digest() == out.digest()  # deterministic


# ------------------------------------------------------------------ the three result sets


ENTRY_BAR = (108, 109, 103, 107)  # bar 8 of BASE: the retest, the model's entry at the line 103


def test_close_mode_buys_at_the_ask_of_the_retest_close_and_the_target_follows_the_fill():
    rows = BASE + [ENTRY_BAR, (107, 108, 104, 106), (106, 120, 105, 118)]
    result, series = run_base(rows)
    (trade,) = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="fill", max_chase=None, from_epoch=0
    )
    # ask = close 107 + spread 0.2; stop 102; target = fill + 2 * (fill - stop) = 107.2 + 10.4
    assert (trade.entry, trade.stop, trade.target) == (D("107.2"), D(102), D("117.6"))
    assert (trade.exit_price, trade.reason, trade.move) == (D("117.6"), "tp", D("10.4"))
    line_basis = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="line", max_chase=None, from_epoch=0
    )
    assert line_basis[0].target == D(105)  # the indicator's own target price (line + 2 * risk)


def test_close_mode_stop_is_tested_before_the_target_when_one_bar_holds_both():
    rows = BASE + [ENTRY_BAR, (107, 119, 100, 110)]  # low 100 <= stop 102 and high 119 >= 117.6
    result, series = run_base(rows)
    (trade,) = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="fill", max_chase=None, from_epoch=0
    )
    assert (trade.reason, trade.exit_price, trade.move) == ("sl", D(102), D("-5.2"))


def test_close_mode_skips_a_chase_beyond_the_limit_and_a_stop_on_the_wrong_side():
    rows = BASE + [ENTRY_BAR, (107, 108, 104, 106)]
    result, series = run_base(rows)
    far = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="fill", max_chase=D("0.5"), from_epoch=0
    )
    assert (
        far == []
    )  # the fill 107.2 is 4.2 from the line 103; the stop distance is 5.2: 4.2 > 0.5 * 5.2
    near = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="fill", max_chase=D(1), from_epoch=0
    )
    assert len(near) == 1


def test_a_short_is_filled_at_the_bid_and_its_stop_is_tested_on_the_ask():
    mirrored = [(200 - o, 200 - low, 200 - h, 200 - c) for (o, h, low, c) in BASE + [ENTRY_BAR]]
    mirrored.append((93, "97.9", 92, 95))  # bid high 97.9 + spread 0.2 = ask high 98.1 >= stop 98
    result, series = run_base(mirrored, TlbParams(swing_length=1, direction="short"))
    (trade,) = tlb_module.simulate_close(
        result, series, spreads(len(mirrored)), basis="fill", max_chase=None, from_epoch=0
    )
    assert trade.side == "short" and trade.entry == D(93)  # sold at the bid
    assert (trade.stop, trade.reason, trade.exit_price, trade.move) == (D(98), "sl", D(98), D(-5))


def test_limit_mode_fills_only_when_the_price_trades_through_the_line():
    touch = BASE + [
        (108, 109, "103.1", 107)
    ]  # bid low 103.1, ask low 103.3: the line 103 is not reached
    result, series = run_base(touch)
    assert (
        tlb_module.simulate_limit(result, series, spreads(len(touch)), basis="fill", from_epoch=0)
        == []
    )
    through = BASE + [(108, 109, "102.7", 107)]  # ask low 102.9 < 103: through the line
    result, series = run_base(through)
    (trade,) = tlb_module.simulate_limit(
        result, series, spreads(len(through)), basis="fill", from_epoch=0
    )
    assert (trade.entry, trade.stop, trade.target) == (D(103), D(102), D(105))
    assert (trade.reason, trade.move) == ("tp", D(2))  # the bar closed at 107, beyond the target


def test_limit_mode_a_retest_bar_that_reaches_the_stop_is_a_fill_then_a_stop_out():
    rows = BASE + [
        (108, 109, "101.9", 107)
    ]  # the model rejects it (no trade); a resting limit filled
    result, series = run_base(rows)
    assert [e.kind for e in result.events()] == ["break", "rejected"]
    (trade,) = tlb_module.simulate_limit(
        result, series, spreads(len(rows)), basis="fill", from_epoch=0
    )
    assert (trade.entry, trade.reason, trade.exit_price, trade.move) == (
        D(103),
        "sl",
        D(102),
        D(-1),
    )


def test_limit_mode_is_cancelled_when_the_window_ends():
    rows = BASE + [(108, 110, 106, 109), (109, 111, 107, 110), (110, 112, 100, 111)]
    result, series = run_base(rows, TlbParams(swing_length=1, direction="long", retest_bars=2))
    # bar 9 is age 3: the window (2) has passed and the order was cancelled before bar 10 dipped
    assert (
        tlb_module.simulate_limit(result, series, spreads(len(rows)), basis="fill", from_epoch=0)
        == []
    )


def test_indicator_trades_are_the_models_own_at_the_line_with_no_spread():
    rows = BASE + [ENTRY_BAR]
    result, _ = run_base(rows)
    (trade,) = tlb_module.indicator_trades(result, 0)
    assert (trade.entry, trade.exit_price, trade.move) == (D(103), D(105), D(2))


def test_results_are_decimals_in_points_and_account_currency_with_commission():
    rows = BASE + [ENTRY_BAR, (107, 108, 104, 106), (106, 120, 105, 118)]
    result, series = run_base(rows)
    trades = tlb_module.simulate_close(
        result, series, spreads(len(rows)), basis="fill", max_chase=None, from_epoch=0
    )
    out = tlb_module.stats(trades, sym(), D("0.1"), D(7))
    # move 10.4 = 1040 points; 1040 ticks * 1.00 per tick per lot * 0.1 lots = 104.00, less 7 * 0.1
    assert out["rows"][0]["points"] == "1040.0" and out["rows"][0]["money"] == "103.30"
    assert (out["total_money"], out["average_money"], out["win_rate"]) == (
        "103.30",
        "103.30",
        "100.0",
    )
    assert out["largest_loss_money"] == "0.00" and out["longest_losing_run"] == 0
    again = tlb_module.stats(trades, sym(), D("0.1"), D(7))
    assert again["hash"] == out["hash"]
    assert tlb_module.stats(trades, sym(), D("0.2"), D(7))["total_money"] == "206.60"


def test_the_longest_losing_run_and_the_largest_loss():
    def trade(move, at):
        entry = D(100)
        return tlb_module.SimTrade(
            "long", at, at, entry, entry, D(90), D(120), at + 1, entry + D(move), "x"
        )

    wins_losses = [trade(m, i) for i, m in enumerate([1, -2, -3, -1, 4, -5, 2])]
    out = tlb_module.stats(wins_losses, sym(), D(1), D(0))
    assert out["longest_losing_run"] == 3 and out["wins"] == 3 and out["trades"] == 7
    assert out["largest_loss_money"] == "-500.00" and out["largest_loss_points"] == "-500.0"
    assert out["total_points"] == "-400.0"
    open_one = tlb_module.SimTrade("long", 1, 1, D(1), D(1), D(0), D(2), None, None, "open")
    assert tlb_module.stats([open_one], sym(), D(1), D(0))["open_trades"] == 1


# ------------------------------------------------------------------ the routes


def fixture_in_db(db, connection_id, count=800):
    row = db.get(Mt5Connection, connection_id)
    xau = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == "XAUUSD.m")
    )
    instrument = history.series_instrument(db, row, xau)
    series = load_fixture()[-count:]
    half = D("0.1")
    db.add_all(
        Candle(
            instrument_id=instrument.id,
            timeframe="1m",
            ts_utc=datetime.fromtimestamp(b.time, UTC),
            open=b.open + half,
            high=b.high + half,
            low=b.low + half,
            close=b.close + half,
            volume=D(100),
            spread=D("0.2"),
            quality_flags="",
        )
        for b in series
    )
    db.commit()
    return series


@pytest.fixture
def xau(client, auth_headers, db):
    made = client.post(f"{API}/connections", json={"label": "tlb"}, headers=auth_headers)
    base = f"{API}/connections/{made.json()['connection']['id']}"
    bridge = FakeBridge(client, made.json()["token"])
    bridge.symbols = [symbol("XAUUSD.m", digits=2)]
    bridge.cycle()
    return base, fixture_in_db(db, made.json()["connection"]["id"])


MODEL_PATH = "/models/trendline-breaker"


def test_the_overlay_route_runs_the_model_on_stored_bars_and_matches_a_direct_run(
    client, auth_headers, xau
):
    base, series = xau
    got = client.get(
        f"{base}{MODEL_PATH}",
        params={"symbol": "XAUUSD.m", "timeframe": "M1", "bars": 800},
        headers=auth_headers,
    )
    assert got.status_code == 200, got.text
    body = got.json()
    direct = run(series, D("0.01"), TlbParams())
    assert body["hash"] == direct.digest() and body["bars"] == 800 and body["price"] == "bid"
    assert [m["marker"] for m in body["markers"]] == [
        {"entry": "B", "tp": "TP", "sl": "SL", "rejected": "X", "time_exit": "CLOSE"}[e.kind]
        if e.side == "long" or e.kind != "entry"
        else "S"
        for e in direct.events()
        if e.kind in ("entry", "tp", "sl", "rejected", "time_exit")
    ]
    assert all(len(s["from_price"].split(".")[-1]) <= 2 for s in body["segments"])  # symbol digits
    assert {"B", "S", "TP", "SL", "X"} >= {m["marker"] for m in body["markers"]}


def test_the_overlay_in_replay_shows_nothing_from_later_bars(client, auth_headers, xau):
    base, series = xau
    cut = datetime.fromtimestamp(series[500].time, UTC).isoformat()
    part = client.get(
        f"{base}{MODEL_PATH}",
        params={"symbol": "XAUUSD.m", "timeframe": "M1", "to": cut},
        headers=auth_headers,
    ).json()
    assert part["last"] == cut and part["bars"] == 501
    direct = run(series[:501], D("0.01"), TlbParams())
    assert part["hash"] == direct.digest()
    assert all(m["epoch"] <= series[500].time for m in part["markers"] + part["events"])
    assert all(s["to_epoch"] <= series[500].time for s in part["segments"])


def test_the_overlay_from_filter_keeps_the_run_and_drops_what_came_before(
    client, auth_headers, xau
):
    base, series = xau
    ask = {"symbol": "XAUUSD.m", "timeframe": "M1", "bars": 800}
    everything = client.get(f"{base}{MODEL_PATH}", params=ask, headers=auth_headers).json()
    start = datetime.fromtimestamp(series[400].time, UTC).isoformat()
    part = client.get(
        f"{base}{MODEL_PATH}", params={**ask, "from": start}, headers=auth_headers
    ).json()
    assert part["hash"] == everything["hash"] and part["from"] == start
    assert part["markers"] == [m for m in everything["markers"] if m["epoch"] >= series[400].time]
    assert all(s["to_epoch"] >= series[400].time for s in part["segments"])
    assert len(part["segments"]) < len(everything["segments"])


def test_the_overlay_checks_its_parameters_and_the_owner(client, auth_headers, xau, db):
    base, _ = xau
    ask = lambda **p: client.get(  # noqa: E731
        f"{base}{MODEL_PATH}",
        params={"symbol": "XAUUSD.m", "timeframe": "M1", **p},
        headers=auth_headers,
    )
    assert ask(direction="sideways").status_code == 422
    assert ask(risk_reward="0").status_code == 422
    assert ask(risk_reward="abc").status_code == 422
    assert ask(swing_length=0).status_code == 422
    from app.core.security import create_access_token
    from app.db.models import User

    other = User(email="tlb-other@example.com", password_hash="x")
    db.add(other)
    db.commit()
    stranger = {"Authorization": f"Bearer {create_access_token(other.id)}"}
    assert (
        client.get(
            f"{base}{MODEL_PATH}",
            params={"symbol": "XAUUSD.m", "timeframe": "M1"},
            headers=stranger,
        ).status_code
        == 404
    )


def test_the_report_route_shows_three_sets_and_a_reproducible_hash(client, auth_headers, xau):
    base, series = xau
    params = {
        "symbol": "XAUUSD.m",
        "timeframe": "M1",
        "lots": "0.01",
        "commission_per_lot": "0",
        "from": datetime.fromtimestamp(series[0].time, UTC).isoformat(),
        "to": datetime.fromtimestamp(series[-1].time, UTC).isoformat(),
    }
    first = client.get(f"{base}{MODEL_PATH}/report", params=params, headers=auth_headers)
    assert first.status_code == 200, first.text
    body = first.json()
    assert set(body["sets"]) == {"indicator", "close", "limit"}
    for one in body["sets"].values():
        assert {
            "trades",
            "win_rate",
            "total_points",
            "total_money",
            "largest_loss_money",
            "longest_losing_run",
            "hash",
        } <= set(one)
    assert body["sets"]["indicator"]["trades"] > 0 and body["bars"] == 800
    assert (
        client.get(f"{base}{MODEL_PATH}/report", params=params, headers=auth_headers).json()["hash"]
        == body["hash"]
    )
    costly = client.get(
        f"{base}{MODEL_PATH}/report",
        params={**params, "commission_per_lot": "7"},
        headers=auth_headers,
    ).json()
    assert costly["hash"] != body["hash"]
    assert (
        costly["sets"]["indicator"]["total_money"] == body["sets"]["indicator"]["total_money"]
    )  # no costs in (a)
    empty = client.get(
        f"{base}{MODEL_PATH}/report",
        params={**params, "from": "2020-01-01T00:00:00+00:00", "to": "2020-01-02T00:00:00+00:00"},
        headers=auth_headers,
    ).json()
    assert empty["sets"] is None and "load history" in empty["note"]
    bad = client.get(
        f"{base}{MODEL_PATH}/report", params={**params, "lots": "0"}, headers=auth_headers
    )
    assert bad.status_code == 422


# ------------------------------------------------------------------ the strategy document


def tlb_doc(version="1.6", **model):
    return {
        "dsl_schema_version": version,
        "meta": {"name": "TLB"},
        "context": {"timeframe": "1m"},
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
        "signal_model": {"type": "trendline_breaker", **model},
    }


def test_the_signal_model_lives_in_schema_1_6_with_checked_parameters():
    ok = validate_dsl(
        tlb_doc(entry_mode="limit_at_line", target_basis="line", max_chase="1.5", risk_reward="2.5")
    )
    assert ok.valid and ok.dsl.signal_model.entry_mode == "limit_at_line"
    assert ok.dsl.signal_model.risk_reward == D("2.5") and ok.dsl.signal_model.swing_length == 5
    old = validate_dsl(tlb_doc(version="1.5"))
    assert not old.valid and any(e.path == "signal_model" for e in old.errors)
    for bad in (
        {"swing_length": 0},
        {"direction": "up"},
        {"risk_reward": 2.5},
        {"entry_mode": "x"},
        {"retest_bars": "5"},
        {"unknown": 1},
    ):
        assert not validate_dsl(tlb_doc(**bad)).valid, bad


def test_engines_that_cannot_run_a_signal_model_refuse_it_with_a_clear_error():
    dsl = StrategyDSL.model_validate(tlb_doc())
    with pytest.raises(SignalModelUnsupported) as caught:
        refuse_signal_model(dsl, "paper trading")
    assert caught.value.code == "SIGNAL_MODEL_UNSUPPORTED" and caught.value.http_status == 422
    assert "trendline_breaker" in caught.value.message and "paper trading" in caught.value.message
    plain = tlb_doc()
    del plain["signal_model"]
    refuse_signal_model(StrategyDSL.model_validate(plain), "paper trading")  # no model: fine
