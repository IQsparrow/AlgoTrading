"""Forex backtest on broker symbols through the API (docs/29 section 11.4, D130), on stand-in
stored bars made the way the bridge sends them (tests/mt5_fake_bridge.py). It covers the defaults
from the connection's account, one trade worked by hand from the stored symbol settings, the
refusals, the reproducible hash, ownership, and that the built-in sample pairs are never used for a
broker symbol."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.security import create_access_token
from app.db.models import Candle, Instrument, Mt5Symbol, User
from app.fx.pairs import ensure_pairs
from tests.mt5_fake_bridge import FakeBridge, epoch, symbol
from tests.test_fx_backtest import _stored_dsl
from tests.test_paper_api import _version

D = Decimal
MT5 = "/api/v1/mt5"
API = "/api/v1"
START = epoch(2026, 1, 5)  # a Monday
HOURS = 96


@pytest.fixture(autouse=True)
def no_spacing(monkeypatch):
    monkeypatch.setattr("app.mt5.service.MIN_INTERVAL", timedelta(0))


def _wave(i: int, base: Decimal, step: Decimal) -> Decimal:
    """A zigzag with a 24-bar period, deterministic, so stops and targets are hit now and then."""
    return base + (abs(i % 24 - 12) - 6) * step


def stored_bars(base: str, step: str, *, spread: int = 20, hours: int = HOURS) -> list[dict]:
    """Closed H1 bars as the bridge sends them (bid prices, spread in points)."""
    out = []
    for i in range(hours):
        bid = _wave(i, D(base), D(step))
        out.append(
            {
                "time": START + i * 3600,
                "open": format(bid, "f"),
                "high": format(bid + D(step) * 2, "f"),
                "low": format(bid - D(step) * 2, "f"),
                "close": format(_wave(i + 1, D(base), D(step)), "f"),
                "tick_volume": 100 + i % 7,
                "spread": spread,
            }
        )
    return out


def usdjpy(**over):
    return symbol(
        "USDJPY.m", digits=3, currency_base="USD", currency_profit="JPY", currency_margin="USD",
        tick_size="0.001", tick_value="0.6", swap_mode=1, swap_long="0", swap_short="-35.4", **over,
    )  # fmt: skip


def gold(**over):
    return symbol(
        "XAUUSD.m", digits=2, contract_size="100", currency_base="XAU", currency_margin="XAU",
        volume_max="50", swap_long="-71.04", swap_short="-84.12", **over,
    )  # fmt: skip


def _connect(client, headers, symbols):
    made = client.post(f"{MT5}/connections", json={"label": "demo"}, headers=headers)
    assert made.status_code == 201, made.text
    connection_id = made.json()["connection"]["id"]
    bridge = FakeBridge(client, made.json()["token"])
    bridge.symbols = symbols
    bridge.cycle()  # first check-in: the symbol list is sent
    return bridge, connection_id


def _load(client, headers, bridge, connection_id, name, bars):
    first, last = bars[0]["time"], bars[-1]["time"]
    made = client.post(
        f"{MT5}/connections/{connection_id}/history-requests",
        json={
            "symbol": name,
            "timeframe": "H1",
            "from": datetime.fromtimestamp(first, UTC).isoformat(),
            "to": datetime.fromtimestamp(last, UTC).isoformat(),
        },
        headers=headers,
    )
    assert made.status_code == 201, made.text
    answer = bridge.check_in()
    for request in answer.json()["want"]["history"]:
        for sent in bridge.send_history(request, bars):
            assert sent.status_code == 200, sent.text


def _series_id(db, connection_id, name) -> str:
    return db.scalar(
        select(Instrument.id).where(
            Instrument.exchange == "MT5",
            Instrument.instrument_token == connection_id,
            Instrument.symbol == name,
        )
    )


def _run(client, headers, version_id, instrument_id, capital="10000", **fx):
    return client.post(
        f"{API}/backtests",
        json={
            "strategy_version_id": version_id,
            "instrument_id": instrument_id,
            "from_ts": datetime.fromtimestamp(START + 24 * 3600, UTC).isoformat(),
            "to_ts": datetime.fromtimestamp(START + HOURS * 3600, UTC).isoformat(),
            "initial_capital": capital,
            **({"fx": fx} if fx else {}),
        },
        headers=headers,
    )


def _eurusd_setup(client, auth_headers, db, symbols=None):
    bridge, cid = _connect(client, auth_headers, symbols or [symbol("EURUSD.m")])
    _load(client, auth_headers, bridge, cid, "EURUSD.m", stored_bars("1.10000", "0.00060"))
    version = _version(client, auth_headers, _stored_dsl())
    return bridge, cid, version, _series_id(db, cid, "EURUSD.m")


# ------------------------------------------------------------------ the happy path


def test_a_broker_run_uses_stored_bars_symbol_settings_and_the_connections_account(
    client, auth_headers, db
):
    ensure_pairs(db)  # the built-in sample exists, and must stay out of a broker run
    _, cid, version, series = _eurusd_setup(client, auth_headers, db)

    answer = _run(client, auth_headers, version, series)  # no fx options at all
    assert answer.status_code == 200, answer.text
    body = answer.json()
    config, snapshot = body["config"], body["data_snapshot"]
    assert config["account_currency"] == "USD" and config["leverage"] == "500"  # the account's
    assert config["symbol"] == "EURUSD.m" and config["source"] == "fx_mt5"
    assert config["calc_mode"] == "0 FOREX" and config["swap_mode"] == "1 POINTS"
    assert snapshot["data_source"] == "fx_mt5" and snapshot["connection_id"] == cid
    settings = snapshot["symbol_settings"]
    assert settings["contract_size"] == "100000.0000000000" and settings["swap_long"]
    assert snapshot["conversion_symbols"] == []  # profit is in USD, the account currency
    assert body["metrics"]["number_of_trades"] > 0
    assert Decimal(body["costs_itemized"]["spread"]) > 0 and Decimal(body["costs_itemized"]["swap"])


def test_one_trade_is_worked_by_hand_from_the_stored_settings(client, auth_headers, db):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    body = _run(client, auth_headers, version, series).json()
    trades = client.get(f"{API}/backtests/{body['id']}/trades", headers=auth_headers).json()
    trade = trades[0]
    lots = D(trade["costs_json"]["lots"])
    entry, exit_ = D(trade["entry_price"]), D(trade["exit_price"])
    move = exit_ - entry if trade["side"] == "BUY" else entry - exit_
    # (exit - entry) x contract_size x lots, in USD (the profit currency and the account's)
    expected = (move * D("100000") * lots).quantize(D("0.01"))
    assert abs(D(trade["gross_pnl"]) - expected) <= D("0.01")
    # The fill is the stored mid +/- half the stored spread: 20 points x 0.00001 / 2 = 0.0001.
    assert lots >= D("0.01") and lots % D("0.01") == 0
    # Swap: nights x (-6.5 x 0.00001 x 100,000 x lots) for a long; the short swap is a credit.
    nights = trade["costs_json"]["fx"]["nights"]
    per_night = (D("-6.5") if trade["side"] == "BUY" else D("1.2")) * D("1") * lots
    assert abs(D(trade["costs_json"]["fx"]["swap"]) - (-per_night * nights)) <= D("0.01")


def test_usdjpy_profit_is_converted_with_stored_bars_at_the_exit_time(client, auth_headers, db):
    ensure_pairs(db)  # the sample USDJPY (about 150) must not be used
    bridge, cid = _connect(client, auth_headers, [usdjpy()])
    bars = stored_bars("150.000", "0.100")
    _load(client, auth_headers, bridge, cid, "USDJPY.m", bars)
    version = _version(client, auth_headers, _stored_dsl())
    series = _series_id(db, cid, "USDJPY.m")
    body = _run(client, auth_headers, version, series).json()
    assert [c["symbol"] for c in body["data_snapshot"]["conversion_symbols"]] == ["USDJPY.m"]
    trades = client.get(f"{API}/backtests/{body['id']}/trades", headers=auth_headers).json()
    # A trade that left on its stop or target is converted at the open of the bar it left on.
    trade = next(t for t in trades if t["exit_reason"] in ("target hit", "stop hit"))
    stored = db.scalars(
        select(Candle).where(
            Candle.instrument_id == series,
            Candle.ts_utc == datetime.fromisoformat(trade["exit_ts"]),
        )
    ).one()
    lots = D(trade["costs_json"]["lots"])
    entry, exit_ = D(trade["entry_price"]), D(trade["exit_price"])
    move = exit_ - entry if trade["side"] == "BUY" else entry - exit_
    expected = move * D("100000") * lots / stored.open  # JPY -> USD at the stored USDJPY open
    assert abs(D(trade["gross_pnl"]) - expected) <= D("0.01")


def test_a_futures_symbol_runs_on_tick_value(client, auth_headers, db):
    es = symbol(
        "ES.m", digits=2, contract_size="50", tick_size="0.25", tick_value="12.5",
        currency_base="USD", currency_margin="USD", calc_mode=1, swap_mode=0,
        volume_min="1", volume_max="10", volume_step="1",
    )  # fmt: skip
    bridge, cid = _connect(client, auth_headers, [es])
    _load(client, auth_headers, bridge, cid, "ES.m", stored_bars("5000.00", "2.00", spread=50))
    version = _version(client, auth_headers, _stored_dsl())
    body = _run(client, auth_headers, version, _series_id(db, cid, "ES.m"), "1000000").json()
    trade = client.get(f"{API}/backtests/{body['id']}/trades", headers=auth_headers).json()[0]
    lots = D(trade["costs_json"]["lots"])
    entry, exit_ = D(trade["entry_price"]), D(trade["exit_price"])
    move = exit_ - entry if trade["side"] == "BUY" else entry - exit_
    expected = move / D("0.25") * D("12.5") * lots  # (exit - entry) / tick_size x tick_value x lots
    assert abs(D(trade["gross_pnl"]) - expected) <= D("0.01")


def test_the_same_request_gives_the_same_hash_and_a_changed_symbol_setting_changes_it(
    client, auth_headers, db
):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    first = _run(client, auth_headers, version, series).json()
    second = _run(client, auth_headers, version, series).json()
    assert first["result_sha256"] == second["result_sha256"]
    assert len(first["result_sha256"]) == 64
    # The hash covers the symbol settings: another swap changes it.
    db.execute(update(Mt5Symbol).where(Mt5Symbol.name == "EURUSD.m").values(swap_long=D("-9")))
    db.commit()
    third = _run(client, auth_headers, version, series).json()
    assert third["result_sha256"] != first["result_sha256"]
    # And so does an option: the form may override the account's currency and leverage.
    other = _run(client, auth_headers, version, series, leverage="20").json()
    assert other["config"]["leverage"] == "20" and other["result_sha256"] != third["result_sha256"]


# ------------------------------------------------------------------ refusals


def test_an_unknown_calculation_mode_is_a_422_that_names_the_mode(client, auth_headers, db):
    bridge, cid = _connect(client, auth_headers, [symbol("AAPL.m", calc_mode=32)])
    _load(client, auth_headers, bridge, cid, "AAPL.m", stored_bars("100.00", "0.10"))
    version = _version(client, auth_headers, _stored_dsl())
    answer = _run(client, auth_headers, version, _series_id(db, cid, "AAPL.m"))
    assert answer.status_code == 422
    assert "calculation mode 32" in answer.json()["error"]["message"]


def test_an_unknown_swap_mode_is_a_422_that_names_the_mode(client, auth_headers, db):
    bridge, cid = _connect(client, auth_headers, [symbol("AAPL.m", swap_mode=7)])
    _load(client, auth_headers, bridge, cid, "AAPL.m", stored_bars("100.00", "0.10"))
    version = _version(client, auth_headers, _stored_dsl())
    answer = _run(client, auth_headers, version, _series_id(db, cid, "AAPL.m"))
    assert answer.status_code == 422
    assert "swap mode 7" in answer.json()["error"]["message"]


def test_a_bar_without_a_spread_refuses_the_run_and_nothing_is_stored(client, auth_headers, db):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    db.execute(
        update(Candle)
        .where(
            Candle.instrument_id == series,
            Candle.ts_utc == datetime.fromtimestamp(START + 50 * 3600, UTC),
        )
        .values(spread=None)
    )
    db.commit()
    answer = _run(client, auth_headers, version, series)
    assert answer.status_code == 422
    assert "no spread" in answer.json()["error"]["message"]
    assert client.get(f"{API}/backtests", headers=auth_headers).json() == []


def test_a_spread_or_swap_typed_into_the_cost_model_is_refused_for_a_broker_symbol(
    client, auth_headers, db
):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    for model, word in (
        ({"spread_pips": "1"}, "spread"),
        ({"swap_long_pips": "-1"}, "swap"),
    ):
        answer = _run(client, auth_headers, version, series, cost_model=model)
        assert answer.status_code == 422 and word in answer.json()["error"]["message"]


def test_no_conversion_bars_refuses_the_run_and_names_the_symbol_to_load(client, auth_headers, db):
    # A JPY account trading EURUSD.m needs USD -> JPY: USDJPY.m is on the connection, with no bars.
    ensure_pairs(db)  # the sample has USDJPY with bars; it must not be used as a fallback
    _, _, version, series = _eurusd_setup(client, auth_headers, db, [symbol("EURUSD.m"), usdjpy()])
    answer = _run(client, auth_headers, version, series, account_currency="JPY")
    assert answer.status_code == 422
    message = answer.json()["error"]["message"]
    assert "USDJPY.m" in message and "Forex > Markets" in message and "H1" in message


def test_a_currency_no_symbol_links_is_refused_even_though_the_sample_has_the_pair(
    client, auth_headers, db
):
    ensure_pairs(db)  # the sample has USDINR; the connection has no symbol linking USD and INR
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    answer = _run(client, auth_headers, version, series, account_currency="INR")
    assert answer.status_code == 422
    assert "no symbol on this connection links USD and INR" in answer.json()["error"]["message"]


def test_conversion_bars_that_stop_early_refuse_the_run(client, auth_headers, db):
    bridge, cid = _connect(client, auth_headers, [symbol("EURUSD.m"), usdjpy()])
    _load(client, auth_headers, bridge, cid, "EURUSD.m", stored_bars("1.10000", "0.00060"))
    # USDJPY.m has only the first 10 hours: by the last traded bar it is 3.6 days old, past the
    # 3 days (a weekend and a day) a conversion bar may be.
    _load(client, auth_headers, bridge, cid, "USDJPY.m", stored_bars("150.000", "0.100", hours=10))
    version = _version(client, auth_headers, _stored_dsl())
    answer = _run(
        client, auth_headers, version, _series_id(db, cid, "EURUSD.m"), account_currency="JPY"
    )
    assert answer.status_code == 422 and "USDJPY.m" in answer.json()["error"]["message"]


def test_a_symbol_with_no_bars_for_the_timeframe_is_told_to_load_history(client, auth_headers, db):
    _, cid, _, series = _eurusd_setup(client, auth_headers, db)
    five = _stored_dsl(timeframe="5m")  # no 5-minute bars are stored
    version = _version(client, auth_headers, five)
    answer = _run(client, auth_headers, version, series)
    assert answer.status_code == 422
    assert "Forex > Markets" in answer.json()["error"]["message"]


def test_another_users_connection_is_not_found(client, auth_headers, db):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    stranger = User(email="stranger@example.com", password_hash="x")
    db.add(stranger)
    db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(stranger.id)}"}
    own_version = _version(client, headers, _stored_dsl())
    assert _run(client, headers, own_version, series).status_code == 404
    mine = client.get(f"{MT5}/connections", headers=auth_headers).json()["items"][0]["id"]
    assert client.get(f"{MT5}/connections/{mine}/series", headers=headers).status_code == 404


# ------------------------------------------------------------------ the list the screen uses


def test_series_lists_symbols_with_stored_bars_and_why_a_backtest_would_be_refused(
    client, auth_headers, db
):
    bridge, cid = _connect(
        client, auth_headers, [symbol("EURUSD.m"), gold(), symbol("AAPL.m", calc_mode=32), usdjpy()]
    )
    _load(client, auth_headers, bridge, cid, "EURUSD.m", stored_bars("1.10000", "0.00060"))
    _load(client, auth_headers, bridge, cid, "AAPL.m", stored_bars("100.00", "0.10", hours=10))
    items = client.get(f"{MT5}/connections/{cid}/series", headers=auth_headers).json()["items"]
    assert [i["symbol"] for i in items] == ["AAPL.m", "EURUSD.m"]  # no bars: not listed
    eur = next(i for i in items if i["symbol"] == "EURUSD.m")
    assert eur["refusal"] is None and eur["instrument_id"] == _series_id(db, cid, "EURUSD.m")
    assert eur["timeframes"][0]["timeframe"] == "H1" and eur["timeframes"][0]["bars"] == HOURS
    aapl = next(i for i in items if i["symbol"] == "AAPL.m")
    assert "calculation mode 32" in aapl["refusal"]


def test_sweeps_on_a_broker_symbol_run_with_no_extra_code(client, auth_headers, db):
    _, _, version, series = _eurusd_setup(client, auth_headers, db)
    answer = client.post(
        f"{API}/backtests/sweeps",
        json={
            "strategy_version_id": version,
            "instrument_id": series,
            "from_ts": datetime.fromtimestamp(START + 24 * 3600, UTC).isoformat(),
            "to_ts": datetime.fromtimestamp(START + HOURS * 3600, UTC).isoformat(),
            "initial_capital": "10000",
            "parameters": [{"path": "risk.stop_loss.value", "values": ["0.3", "0.5"]}],
        },
        headers=auth_headers,
    )
    assert answer.status_code in (200, 201), answer.text


def test_the_sample_pair_run_is_unchanged_and_still_reads_the_synthetic_sample(
    client, auth_headers, db
):
    from app.fx.pairs import list_pairs

    ensure_pairs(db)
    eurusd = next(i for i, _ in list_pairs(db) if i.symbol == "EURUSD")
    version = _version(client, auth_headers, _stored_dsl())
    answer = client.post(
        f"{API}/backtests",
        json={
            "strategy_version_id": version,
            "instrument_id": eurusd.id,
            "from_ts": "2020-01-01T00:00:00Z",
            "to_ts": "2100-01-01T00:00:00Z",
            "initial_capital": "500000",
        },
        headers=auth_headers,
    )
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["data_snapshot"]["data_source"] == "fx_synthetic"
    assert "symbol_settings" not in body["data_snapshot"] and "calc_mode" not in body["config"]
