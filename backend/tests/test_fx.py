"""Forex foundation (docs/17 P2.1 and P2.3): pairs, sessions, maths, costs, data, API."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.errors import ValidationError
from app.core.security import create_access_token
from app.data.quality import validate_bars
from app.data.service import run_ingestion
from app.data.synthetic import SyntheticAdapter
from app.db.models import Candle, Instrument, User
from app.fx import costs, math
from app.fx import sessions as fx_sessions
from app.fx.costs import FxCostModel
from app.fx.data import (
    FxSyntheticAdapter,
    aggregate,
    bucket_start,
    build_history,
    parse_fx_csv,
    spec_for,
)
from app.fx.math import PairTerms
from app.fx.pairs import DEFAULT_PAIRS, ensure_pairs, list_pairs

API = "/api/v1"
NOW = datetime(2026, 11, 28, 6, 0, tzinfo=UTC)  # a Saturday
EURUSD = PairTerms("EURUSD", "EUR", "USD", Decimal("0.0001"))
USDJPY = PairTerms("USDJPY", "USD", "JPY", Decimal("0.01"))
RATES = {"USDINR": Decimal("84"), "USDJPY": Decimal("150"), "EURUSD": Decimal("1.08")}
START, END = datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC)


def _utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


# ------------------------------------------------------------------ sessions


def test_the_week_runs_from_sunday_17_to_friday_17_new_york():
    # November is winter time in New York: 17:00 there is 22:00 UTC.
    assert not fx_sessions.is_open(_utc(2026, 11, 22, 21, 59))  # Sunday, just before
    assert fx_sessions.is_open(_utc(2026, 11, 22, 22, 0))
    assert fx_sessions.is_open(_utc(2026, 11, 27, 21, 59))  # Friday, just before the close
    assert not fx_sessions.is_open(_utc(2026, 11, 27, 22, 0))
    assert not fx_sessions.is_open(_utc(2026, 11, 28, 12, 0))  # Saturday
    # July is summer time: 17:00 New York is 21:00 UTC.
    assert fx_sessions.is_open(_utc(2026, 7, 5, 21, 0))
    assert not fx_sessions.is_open(_utc(2026, 7, 5, 20, 59))


def test_a_trading_day_ends_at_the_rollover_and_naive_times_are_refused():
    assert fx_sessions.trading_day(_utc(2026, 11, 24, 21, 59)).isoformat() == "2026-11-24"
    assert fx_sessions.trading_day(_utc(2026, 11, 24, 22, 0)).isoformat() == "2026-11-25"
    assert fx_sessions.day_open_utc(fx_sessions.trading_day(_utc(2026, 11, 25, 3))) == _utc(
        2026, 11, 24, 22
    )
    with pytest.raises(ValueError):
        fx_sessions.is_open(datetime(2026, 11, 24, 12))


def test_named_sessions_overlap_and_the_next_change_is_found():
    assert fx_sessions.active_sessions(_utc(2026, 11, 25, 14, 0)) == ["london", "new_york"]
    assert "tokyo" in fx_sessions.active_sessions(_utc(2026, 11, 25, 2, 0))
    assert fx_sessions.active_sessions(NOW) == []
    assert fx_sessions.next_change(NOW) == _utc(2026, 11, 29, 22)  # opens Sunday
    assert fx_sessions.next_change(_utc(2026, 11, 25, 12)) == _utc(2026, 11, 27, 22)


# ------------------------------------------------------------------ maths


def test_pip_value_depends_on_the_quote_and_account_currency():
    one = Decimal("1")
    assert math.pip_value(EURUSD, one, "USD", RATES) == Decimal("10.00")
    assert math.pip_value(EURUSD, one, "INR", RATES) == Decimal("840.00")
    assert math.pip_value(USDJPY, one, "USD", RATES) == Decimal("6.67")  # 1000 JPY / 150
    assert math.pip_value(USDJPY, Decimal("0.1"), "INR", RATES) == Decimal("56.00")  # via USD
    assert math.pip_value(EURUSD, Decimal("0.01"), "USD", RATES) == Decimal("0.10")


def test_profit_is_pips_times_pip_value_and_shorts_gain_on_a_fall():
    long = math.pnl(EURUSD, "BUY", Decimal("1"), Decimal("1.0800"), Decimal("1.0850"), "USD", RATES)
    assert long == Decimal("500.00")  # 50 pips x 10
    short = math.pnl(
        USDJPY, "SELL", Decimal("0.5"), Decimal("150.00"), Decimal("149.20"), "USD", RATES
    )
    assert short == Decimal("266.67")  # 80 pips x 500 JPY, / 150
    loss = math.pnl(EURUSD, "BUY", Decimal("0.1"), Decimal("1.08"), Decimal("1.0790"), "INR", RATES)
    assert loss == Decimal("-840.00")
    assert math.pips(EURUSD, Decimal("0.0050")) == Decimal("50")


def test_conversion_uses_direct_inverse_or_usd_and_says_what_is_missing():
    assert math.conversion_rate("USD", "INR", RATES) == Decimal("84")
    assert math.convert(Decimal("8400"), "INR", "USD", RATES) == Decimal("100")
    assert math.conversion_rate("EUR", "INR", RATES) == Decimal("90.72")
    assert math.conversion_rate("JPY", "INR", RATES) == Decimal("0.56")
    with pytest.raises(ValidationError) as err:
        math.conversion_rate("CHF", "INR", RATES)
    assert "CHFINR" in err.value.details["needs"]


def test_position_size_rounds_down_so_risk_never_exceeds_what_was_asked():
    result = math.position_size(
        EURUSD,
        equity=Decimal("10000"),
        risk_fraction=Decimal("0.01"),
        stop_pips=Decimal("23"),
        account_ccy="USD",
        rates=RATES,
    )
    assert result.lots == Decimal("0.43")  # 100 / (23 x 10) = 0.4347...
    assert result.risk_amount == Decimal("98.90") <= result.risk_asked == Decimal("100.00")
    assert result.units == Decimal("43000")
    capped = math.position_size(
        EURUSD,
        equity=Decimal("10000"),
        risk_fraction=Decimal("0.01"),
        stop_pips=Decimal("23"),
        account_ccy="USD",
        rates=RATES,
        max_lots=Decimal("0.2"),
    )
    assert capped.lots == Decimal("0.20")
    tiny = math.position_size(
        EURUSD,
        equity=Decimal("100"),
        risk_fraction=Decimal("0.001"),
        stop_pips=Decimal("50"),
        account_ccy="USD",
        rates=RATES,
    )
    assert tiny.lots == 0
    for bad in (
        {"equity": Decimal("0")},
        {"stop_pips": Decimal("0")},
        {"risk_fraction": Decimal("2")},
    ):
        args = {
            "equity": Decimal("1000"),
            "risk_fraction": Decimal("0.01"),
            "stop_pips": Decimal("10"),
            **bad,
        }
        with pytest.raises(ValidationError):
            math.position_size(EURUSD, account_ccy="USD", rates=RATES, **args)


def test_margin_and_notional():
    assert math.notional(EURUSD, Decimal("1"), "USD", RATES) == Decimal("108000.00")
    assert math.margin_required(EURUSD, Decimal("1"), Decimal("50"), "USD", RATES) == Decimal(
        "2160.00"
    )
    with pytest.raises(ValidationError):
        math.margin_required(EURUSD, Decimal("1"), Decimal("0"), "USD", RATES)


# ------------------------------------------------------------------ costs


def test_a_buy_fills_at_the_ask_and_a_sell_at_the_bid():
    model = FxCostModel(slippage_pips=Decimal("0.5"))
    spread = Decimal("0.0002")
    assert costs.fill_price(model, EURUSD, "BUY", Decimal("1.0800"), spread) == Decimal("1.08015")
    assert costs.fill_price(model, EURUSD, "SELL", Decimal("1.0800"), spread) == Decimal("1.07985")


def test_the_spread_comes_from_the_model_then_the_bar_then_the_pair():
    typical = Decimal("0.8")
    assert costs.spread_for(
        FxCostModel(spread_pips=Decimal("2")), EURUSD, Decimal("0.0001"), typical
    ) == Decimal("0.0002")
    assert costs.spread_for(FxCostModel(), EURUSD, Decimal("0.00013"), typical) == Decimal(
        "0.00013"
    )
    assert costs.spread_for(FxCostModel(), EURUSD, None, typical) == Decimal("0.00008")
    limit = FxCostModel(max_spread_pips=Decimal("3"))
    assert costs.spread_refusal(limit, EURUSD, Decimal("0.0002")) is None
    assert "above the limit" in costs.spread_refusal(limit, EURUSD, Decimal("0.0005"))


def test_round_trip_costs_are_itemised_and_wednesday_counts_three_nights():
    model = FxCostModel(
        commission_per_lot=Decimal("3.5"),
        swap_long_pips=Decimal("-0.6"),
        swap_short_pips=Decimal("0.2"),
    )
    args = dict(
        lots=Decimal("1"),
        entry_spread=Decimal("0.0001"),
        exit_spread=Decimal("0.0003"),
        account_ccy="USD",
        rates=RATES,
    )
    # Tuesday 12:00 to Thursday 12:00 UTC: Tuesday's and Wednesday's rollovers -> 1 + 3 nights.
    held = costs.round_trip_costs(
        model,
        EURUSD,
        side="BUY",
        entry_ts=_utc(2026, 11, 24, 12),
        exit_ts=_utc(2026, 11, 26, 12),
        **args,
    )
    assert held.nights == 4
    assert held.spread == Decimal("20.00")  # the average spread of 2 pips on 1 lot
    assert held.commission == Decimal("7.00")  # both sides
    assert held.swap == Decimal("24.00")  # 0.6 pips x 10 x 4 nights, a charge
    assert held.charged == Decimal("31.00") and held.total == Decimal("51.00")
    short = costs.round_trip_costs(
        model,
        EURUSD,
        side="SELL",
        entry_ts=_utc(2026, 11, 24, 12),
        exit_ts=_utc(2026, 11, 24, 23),
        **args,
    )
    assert short.nights == 1 and short.swap == Decimal("-2.00")  # a credit
    intraday = costs.round_trip_costs(
        model,
        EURUSD,
        side="BUY",
        entry_ts=_utc(2026, 11, 24, 12),
        exit_ts=_utc(2026, 11, 24, 15),
        **args,
    )
    assert intraday.nights == 0 and intraday.swap == 0
    assert costs.swap_nights(_utc(2026, 11, 27, 12), _utc(2026, 11, 30, 12)) == 1  # over a weekend


def test_the_cost_model_is_versioned_and_rejects_floats_and_unknown_fields():
    base = FxCostModel()
    changed = FxCostModel.from_dict({"spread_pips": "1.2", "commission_currency": "eur"})
    assert changed.spread_pips == Decimal("1.2") and changed.commission_currency == "EUR"
    assert base.version_hash() != changed.version_hash()
    assert base.version_hash() == FxCostModel(notes="other words").version_hash()
    for bad in (
        {"spread_pips": 1.5},
        {"tax": "1"},
        {"slippage_pips": "-1"},
        {"swap_long_pips": "x"},
    ):
        with pytest.raises(ValidationError):
            FxCostModel.from_dict(bad)


# ------------------------------------------------------------------ data


def test_synthetic_history_is_reproducible_and_covers_only_the_open_market():
    first = build_history("EURUSD", NOW)
    again = build_history("EURUSD", NOW)
    assert first["1m"] == again["1m"] and first["1d"] == again["1d"]
    minutes = first["1m"]
    assert len(minutes) == 5 * 1440  # one full week of minutes
    assert all(fx_sessions.is_open(b.ts_utc) for b in minutes)
    assert all(b.spread is not None and b.spread > 0 for b in minutes)
    assert all(b.low <= min(b.open, b.close) and b.high >= max(b.open, b.close) for b in minutes)
    assert len(first["1d"]) == 250 and first["1d"][-1].ts_utc == _utc(2026, 11, 26, 22)
    assert first["1d"][-1].close == minutes[-1].close  # daily and intraday agree
    assert first["60m"][0].open == minutes[0].open
    assert build_history("GBPUSD", NOW)["1m"][0].open != minutes[0].open
    wide = [b.spread for b in minutes if b.ts_utc.hour == 22 and b.ts_utc.minute < 10]
    assert min(wide) > max(b.spread for b in minutes if b.ts_utc.hour == 14)  # rollover is wider


def test_intraday_bars_align_to_utc_and_daily_bars_to_the_rollover():
    assert bucket_start(_utc(2026, 11, 25, 14, 37), "15m") == _utc(2026, 11, 25, 14, 30)
    assert bucket_start(_utc(2026, 11, 25, 23, 5), "1d") == _utc(2026, 11, 25, 22)
    bars = build_history("USDJPY", NOW)["1m"][:60]
    hour = aggregate(bars, "60m")
    assert len(hour) == 1 and hour[0].high == max(b.high for b in bars)
    assert hour[0].spread > 0


def test_quality_treats_the_weekend_as_closed_not_as_a_gap():
    bars = build_history("EURUSD", NOW)["60m"]
    clean, report = validate_bars(bars, "60m", "FX")
    assert report.gaps == 0 and report.off_session == 0 and len(clean) == len(bars)
    holed = bars[:10] + bars[12:]
    assert validate_bars(holed, "60m", "FX")[1].gaps == 1
    _, as_indian = validate_bars(bars, "60m")
    assert as_indian.off_session > 0  # the same bars fail the NSE session check


def test_csv_reads_mid_prices_bid_and_ask_and_reads_bare_times_as_utc():
    spec = spec_for("EURUSD")
    mid = parse_fx_csv(
        io.StringIO(
            "timestamp,open,high,low,close,volume,spread_pips\n"
            "2026-11-25T10:00:00,1.0800,1.0810,1.0795,1.0805,120,1.5\n"
            "2026-11-25T15:30:00+05:30,1.0805,1.0808,1.0801,1.0802,,\n"
            "bad,row,,,,,\n"
        ),
        spec,
    )
    assert mid.rejected_rows == 1 and len(mid.bars) == 2
    assert mid.bars[0].ts_utc == _utc(2026, 11, 25, 10) and mid.bars[0].spread == Decimal("0.00015")
    assert mid.bars[1].ts_utc == _utc(2026, 11, 25, 10) and mid.bars[1].spread == Decimal("0.00008")
    quoted = parse_fx_csv(
        io.StringIO(
            "timestamp,bid_open,bid_high,bid_low,bid_close,ask_open,ask_high,ask_low,ask_close\n"
            "2026-11-25T10:00:00Z,1.0800,1.0810,1.0790,1.0804,1.0802,1.0812,1.0792,1.0806\n"
            "2026-11-25T10:01:00Z,1.0800,1.0810,1.0790,1.0806,1.0802,1.0812,1.0792,1.0804\n"
        ),
        spec,
    )
    assert quoted.rejected_rows == 1  # ask below bid
    bar = quoted.bars[0]
    assert (bar.open, bar.high, bar.low, bar.close) == (
        Decimal("1.0801"),
        Decimal("1.0811"),
        Decimal("1.0791"),
        Decimal("1.0805"),
    )
    assert bar.spread == Decimal("0.0002")
    with pytest.raises(ValidationError):
        parse_fx_csv(io.StringIO("timestamp,open,high\n"), spec)


def _pair(db, symbol="EURUSD") -> Instrument:
    ensure_pairs(db)
    return next(i for i, _ in list_pairs(db) if i.symbol == symbol)


def test_pairs_are_created_once_and_bars_keep_their_spread(db):
    assert ensure_pairs(db) == len(DEFAULT_PAIRS) and ensure_pairs(db) == 0
    eurusd = _pair(db)
    assert (eurusd.exchange, eurusd.segment, eurusd.tick_size) == (
        "FX",
        "FX_PAIR",
        Decimal("0.00001"),
    )
    job = run_ingestion(db, FxSyntheticAdapter(NOW), eurusd, "60m", START, END)
    assert job.status == "SUCCEEDED" and job.rows_ingested == 120
    assert job.quality_report_json["off_session"] == 0
    db.refresh(eurusd)
    assert eurusd.data_source == "fx_synthetic"
    stored = db.scalars(select(Candle).where(Candle.instrument_id == eurusd.id)).all()
    assert all(c.spread is not None and c.spread > 0 for c in stored)


def test_sources_are_not_mixed_and_indian_adapters_cannot_write_to_a_pair(db, tmp_path):
    from app.fx.data import FxCSVAdapter

    eurusd = _pair(db)
    assert (
        run_ingestion(db, FxSyntheticAdapter(NOW), eurusd, "1d", START, END).status == "SUCCEEDED"
    )
    (tmp_path / "EURUSD_1d.csv").write_text(
        "timestamp,open,high,low,close\n2026-11-24T22:00:00Z,1.08,1.09,1.07,1.085\n"
    )
    mixed = run_ingestion(db, FxCSVAdapter(tmp_path), eurusd, "1d", START, END)
    assert mixed.status == "FAILED" and "not mixed" in mixed.error
    wrong = run_ingestion(db, SyntheticAdapter(NOW), eurusd, "1d", START, END)
    assert wrong.status == "FAILED" and "Forex data source" in wrong.error
    stock = Instrument(symbol="RELIANCE", exchange="NSE", segment="EQ", name="Reliance")
    db.add(stock)
    db.commit()
    other = run_ingestion(db, FxSyntheticAdapter(NOW), stock, "1d", START, END)
    assert other.status == "FAILED" and "not a Forex pair" in other.error


# ------------------------------------------------------------------ API


def test_pairs_market_and_candles_routes(client, auth_headers, db):
    eurusd = _pair(db)
    body = client.get(f"{API}/fx/pairs", headers=auth_headers).json()
    assert body["badge"] == "GLOBAL-SIM" and len(body["items"]) == len(DEFAULT_PAIRS)
    row = next(p for p in body["items"] if p["symbol"] == "USDJPY")
    assert (row["pip_size"], row["quote_precision"], row["contract_size"]) == ("0.01", 3, 100000)
    assert (
        client.get(f"{API}/fx/pairs/{eurusd.id}", headers=auth_headers).json()["symbol"] == "EURUSD"
    )
    assert client.get(f"{API}/fx/pairs/nope", headers=auth_headers).status_code == 404

    market = client.get(f"{API}/fx/market", headers=auth_headers).json()
    assert market["badge"] == "GLOBAL-SIM"
    assert (market["closes_at"] is None) != (market["opens_at"] is None)

    # The Indian instrument list never shows a pair unless Forex is asked for.
    assert client.get(f"{API}/instruments", headers=auth_headers).json() == [] or all(
        i["exchange"] != "FX" for i in client.get(f"{API}/instruments", headers=auth_headers).json()
    )
    listed = client.get(f"{API}/instruments?exchange=FX", headers=auth_headers).json()
    assert {i["symbol"] for i in listed} == {p.symbol for p in DEFAULT_PAIRS}

    # The first chart request provisions synthetic Forex history; rows carry the spread.
    rows = client.get(
        f"{API}/candles?instrument_id={eurusd.id}&timeframe=60m&limit=5", headers=auth_headers
    ).json()
    assert len(rows) == 5 and len(rows[0]) == 9 and Decimal(rows[0][8]) > 0
    db.expire_all()
    assert db.get(Instrument, eurusd.id).data_source == "fx_synthetic"


def test_position_size_and_cost_estimate_routes(client, auth_headers, db):
    eurusd = _pair(db)
    sized = client.post(
        f"{API}/fx/position-size",
        json={
            "instrument_id": eurusd.id,
            "equity": "500000",
            "risk_percent": "1",
            "stop_pips": "25",
            "account_currency": "INR",
            "leverage": "50",
        },
        headers=auth_headers,
    )
    assert sized.status_code == 200, sized.text
    body = sized.json()
    usdinr = Decimal(body["rates_used"]["USDINR"])
    per_lot = (Decimal("10") * usdinr).quantize(Decimal("0.01"))
    assert Decimal(body["pip_value_per_lot"]) == per_lot
    assert Decimal(body["risk_amount"]) <= Decimal(body["risk_asked"]) == Decimal("5000.00")
    assert Decimal(body["lots"]) > 0 and body["too_small"] is False and Decimal(body["margin"]) > 0
    assert body["data_source"] == "fx_synthetic"

    bad = client.post(
        f"{API}/fx/position-size",
        json={
            "instrument_id": eurusd.id,
            "equity": 500000.5,
            "risk_percent": "1",
            "stop_pips": "25",
            "account_currency": "INR",
        },
        headers=auth_headers,
    )
    assert bad.status_code == 422  # money must be a string

    estimate = client.post(
        f"{API}/fx/estimate-costs",
        json={
            "instrument_id": eurusd.id,
            "side": "BUY",
            "lots": "0.5",
            "entry_ts": "2026-11-24T12:00:00Z",
            "exit_ts": "2026-11-26T12:00:00Z",
            "account_currency": "USD",
            "model": {"commission_per_lot": "3.5", "swap_long_pips": "-0.6"},
        },
        headers=auth_headers,
    )
    assert estimate.status_code == 200, estimate.text
    result = estimate.json()
    assert result["costs"]["nights"] == 4 and result["spread_pips_used"] == "0.8"
    assert result["costs"]["spread"] == "4.00" and result["costs"]["commission"] == "3.50"
    assert result["costs"]["swap"] == "12.00"
    unknown = client.post(
        f"{API}/fx/estimate-costs",
        json={
            "instrument_id": eurusd.id,
            "side": "BUY",
            "lots": "1",
            "entry_ts": "2026-11-24T12:00:00Z",
            "exit_ts": "2026-11-24T13:00:00Z",
            "account_currency": "USD",
            "model": {"tax": "1"},
        },
        headers=auth_headers,
    )
    assert unknown.status_code == 422


def test_owner_only_actions_and_clearing_a_series(client, auth_headers, db):
    eurusd = _pair(db)
    client.get(
        f"{API}/candles?instrument_id={eurusd.id}&timeframe=1d&limit=1", headers=auth_headers
    )
    member = User(email="fx-member@example.com", password_hash="x", role="member")
    db.add(member)
    db.commit()
    as_member = {"Authorization": f"Bearer {create_access_token(member.id)}"}
    assert client.post(f"{API}/fx/pairs/seed", headers=as_member).status_code == 403
    assert client.delete(f"{API}/fx/pairs/{eurusd.id}/bars", headers=as_member).status_code == 403
    assert client.get(f"{API}/fx/pairs", headers=as_member).status_code == 200

    cleared = client.delete(f"{API}/fx/pairs/{eurusd.id}/bars", headers=auth_headers)
    assert cleared.status_code == 200 and cleared.json()["removed"] > 0
    db.expire_all()
    assert db.scalar(select(func.count(Candle.id)).where(Candle.instrument_id == eurusd.id)) == 0
    assert db.get(Instrument, eurusd.id).data_source == ""
    assert client.post(f"{API}/fx/pairs/seed", headers=auth_headers).json()["created"] == 0


def test_backtests_and_paper_trading_on_a_pair_are_refused_for_now(client, auth_headers, db):
    from tests.test_paper_api import PAPER, _account, _dsl, _version

    eurusd = _pair(db)
    version_id = _version(client, auth_headers, _dsl())
    account_id = _account(client, auth_headers)
    deploy = client.post(
        f"{PAPER}/deployments",
        json={
            "account_id": account_id,
            "strategy_version_id": version_id,
            "instrument_id": eurusd.id,
            "from_ts": "2026-11-23T00:00:00Z",
            "slippage_bps": "5",
        },
        headers=auth_headers,
    )
    assert deploy.status_code == 422 and deploy.json()["error"]["code"] == "FOREX_NOT_AVAILABLE"
    from app.fx.pairs import ForexNotReady, refuse_trading

    with pytest.raises(ForexNotReady):
        refuse_trading(eurusd, "a backtest")
    refuse_trading(Instrument(symbol="X", exchange="NSE", segment="EQ"), "a backtest")
