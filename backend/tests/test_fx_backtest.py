"""Forex backtest (docs/17 P2.4 and P2.5): fills on bid and ask, lots, margin, swap, weekend,
sessions, conversion, and a reproducible stored run."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError as PydanticError

from app.db.models import Instrument
from app.fx.backtest import FxBar, FxSimConfig, simulate_fx
from app.fx.costs import FxCostModel
from app.fx.math import PairTerms
from app.fx.pairs import ensure_pairs, list_pairs
from app.strategies.dsl import StrategyDSL
from tests.test_paper_api import _version

API = "/api/v1"
EURUSD = PairTerms("EURUSD", "EUR", "USD", Decimal("0.0001"))
HOUR = timedelta(hours=1)
SPREAD = Decimal("0.0002")
TUESDAY = datetime(2026, 11, 24, 8, 0, tzinfo=UTC)
FRIDAY = datetime(2026, 11, 27, 19, 0, tzinfo=UTC)  # the week closes at 22:00 UTC


def _group(left: str, op: str, const: str) -> dict:
    return {
        "type": "group",
        "op": "AND",
        "conditions": [{"type": "compare", "left": left, "op": op, "right": {"const": const}}],
    }


NEVER = _group("close", "<", "0")


def _dsl(
    *,
    entry: dict = NEVER,
    short_entry: dict | None = None,
    sizing: tuple[str, str] = ("fixed_qty", "1"),
    stop: tuple[str, str] = ("points", "0.0050"),
    target: tuple[str, str] | None = ("points", "0.0100"),
    context: dict | None = None,
    version: str | None = None,
) -> StrategyDSL:
    doc: dict = {
        "dsl_schema_version": version or ("1.1" if short_entry else "1.0"),
        "meta": {"name": "fx test"},
        "context": {"timeframe": "60m", **(context or {})},
        "indicators": [],
        "entry": entry,
        "exit": NEVER,
        "risk": {
            "position_sizing": {"method": sizing[0], "value": sizing[1]},
            "stop_loss": {"method": stop[0], "value": stop[1]},
        },
    }
    if target:
        doc["risk"]["target"] = {"method": target[0], "value": target[1]}
    if short_entry:
        doc["short_entry"], doc["short_exit"] = short_entry, NEVER
    return StrategyDSL.model_validate(doc)


def _bars(
    start: datetime, rows: list[tuple[str, str, str, str]], gaps: dict[int, datetime] | None = None
):
    out, ts = [], start
    for i, (o, h, low, c) in enumerate(rows):
        ts = (gaps or {}).get(i, ts)
        out.append(
            FxBar(ts, Decimal(o), Decimal(h), Decimal(low), Decimal(c), Decimal(100), SPREAD)
        )
        ts += HOUR
    return out


def _config(**overrides) -> FxSimConfig:
    base = dict(
        terms=EURUSD,
        account_ccy="USD",
        initial_capital=Decimal("100000"),
        cost_model=FxCostModel(),
        typical_spread_pips=Decimal("0.8"),
        tick=Decimal("0.00001"),
        interval=HOUR,
    )
    return FxSimConfig(**{**base, **overrides})


LONG_DAY = [
    ("1.0800", "1.0802", "1.0798", "1.0800"),  # signal: close below 1.0805
    ("1.0800", "1.0810", "1.0799", "1.0808"),  # fill at this open
    ("1.0808", "1.0905", "1.0806", "1.0900"),  # the bid reaches the target
    ("1.0900", "1.0902", "1.0898", "1.0900"),
]
LONG_RULE = _group("close", "<", "1.0805")


def test_a_long_buys_at_the_ask_and_its_target_is_tested_on_the_bid():
    bars = _bars(TUESDAY, LONG_DAY)
    model = FxCostModel(commission_per_lot=Decimal("3.5"))
    result = simulate_fx(_dsl(entry=LONG_RULE), bars, _config(cost_model=model), start_ts=TUESDAY)
    (trade,) = result.trades
    assert trade.entry_ts == bars[1].ts  # decided at bar 0's close, filled at bar 1's open
    assert trade.entry_price == Decimal("1.0801")  # mid 1.0800 plus half the spread
    assert trade.exit_price == Decimal("1.0901") and trade.exit_reason == "target hit"
    assert (trade.lots, trade.units, trade.pips) == (Decimal("1"), 100000, Decimal("100"))
    assert trade.gross_pnl == Decimal("1000") and trade.commission == Decimal("7.0")
    assert trade.spread_cost == Decimal("20") and trade.nights == 0 and trade.swap == 0
    assert trade.net_pnl == Decimal("993.0")
    assert result.final_equity == Decimal("100993.0")
    assert [ts for ts, _ in result.equity] == [b.ts for b in bars]


def test_a_target_that_only_the_mid_price_reaches_does_not_fill():
    last = ("1.0900", "1.0900", "1.0898", "1.0900")
    rows = [*LONG_DAY[:2], ("1.0808", "1.09015", "1.0806", "1.0900"), last]
    result = simulate_fx(_dsl(entry=LONG_RULE), _bars(TUESDAY, rows), _config(), start_ts=TUESDAY)
    (trade,) = result.trades  # the bid high was 1.09005, below the 1.0901 target
    assert trade.exit_reason == "end of test"
    assert trade.exit_price == Decimal("1.0899")  # the last bid


def test_profit_is_converted_to_the_account_currency():
    bars = _bars(TUESDAY, LONG_DAY)
    model = FxCostModel(commission_per_lot=Decimal("3.5"))
    result = simulate_fx(
        _dsl(entry=LONG_RULE),
        bars,
        _config(cost_model=model, account_ccy="INR", initial_capital=Decimal("5000000")),
        start_ts=TUESDAY,
        rates_at=lambda _ts: {"USDINR": Decimal("84")},
    )
    (trade,) = result.trades
    assert trade.gross_pnl == Decimal("84000") and trade.commission == Decimal("588.0")
    assert result.final_equity == Decimal("5083412.0")
    with pytest.raises(Exception, match="no rate to convert"):
        simulate_fx(_dsl(entry=LONG_RULE), bars, _config(account_ccy="INR"), start_ts=TUESDAY)


WEEKEND = [
    ("1.0800", "1.0802", "1.0798", "1.0800"),  # Friday 19:00: short signal
    ("1.0800", "1.0803", "1.0797", "1.0801"),  # 20:00: sell at the bid
    ("1.0801", "1.0805", "1.0799", "1.0802"),  # 21:00: last bar of the week
    ("1.0850", "1.0855", "1.0845", "1.0850"),  # Sunday 22:00: gap up through the stop
    ("1.0850", "1.0852", "1.0848", "1.0850"),
]
SUNDAY = datetime(2026, 11, 29, 22, 0, tzinfo=UTC)
SHORT_RULE = _group("close", "<", "1.0801")


def _weekend(**config):
    dsl = _dsl(
        short_entry=SHORT_RULE,
        sizing=("risk_per_trade", "1"),
        stop=("points", "0.0030"),
        target=None,
    )
    model = FxCostModel(swap_short_pips=Decimal("-0.5"))
    cfg = _config(initial_capital=Decimal("10000"), cost_model=model, **config)
    return simulate_fx(dsl, _bars(FRIDAY, WEEKEND, {3: SUNDAY}), cfg, start_ts=FRIDAY)


def test_a_weekend_gap_fills_the_stop_at_the_open_and_costs_more_than_planned():
    (trade,) = _weekend().trades
    assert trade.side == "SHORT" and trade.entry_price == Decimal("1.0799")  # the bid
    assert trade.lots == Decimal("0.33")  # 1% of 10,000 over a 30-pip stop, rounded down
    assert trade.exit_ts == SUNDAY and trade.exit_price == Decimal("1.0851")  # the ask at the open
    assert trade.exit_reason == "stop loss hit (gap through)"
    assert trade.gross_pnl == Decimal("-171.600")  # 52 pips, not the planned 30
    assert trade.nights == 1 and trade.swap == Decimal("1.6500")  # Friday's rollover, a charge
    assert trade.net_pnl == Decimal("-173.2500")


def test_flatten_before_weekend_closes_on_the_last_bar_and_blocks_new_entries():
    result = _weekend(flatten_before_weekend=True)
    (trade,) = result.trades
    assert trade.exit_reason == "closed before the weekend"
    assert trade.exit_price == Decimal("1.0803")  # the ask at Friday's last close
    assert trade.exit_ts == datetime(2026, 11, 27, 22, 0, tzinfo=UTC) and trade.nights == 0
    assert trade.gross_pnl == Decimal("-13.200")


def test_market_sessions_limit_entries_to_the_named_centres():
    night = datetime(2026, 11, 25, 2, 0, tzinfo=UTC)  # Tokyo hours
    rows = [("1.0800", "1.0802", "1.0798", "1.0800")] * 9  # 02:00 .. 10:00 UTC
    dsl = _dsl(entry=LONG_RULE, target=None, context={"market_sessions": ["london"]}, version="1.4")
    bars = _bars(night, rows)
    (trade,) = simulate_fx(dsl, bars, _config(), start_ts=night).trades
    assert trade.entry_ts == datetime(2026, 11, 25, 9, 0, tzinfo=UTC)  # London opens at 08:00
    everywhere = simulate_fx(_dsl(entry=LONG_RULE, target=None), bars, _config(), start_ts=night)
    assert everywhere.trades[0].entry_ts == night + HOUR


def test_market_sessions_need_version_1_4():
    with pytest.raises(PydanticError, match="requires dsl_schema_version 1.4"):
        _dsl(entry=LONG_RULE, context={"market_sessions": ["london"]}, version="1.3")
    with pytest.raises(PydanticError):
        _dsl(entry=LONG_RULE, context={"market_sessions": ["london", "london"]}, version="1.4")


def test_an_abnormal_spread_refuses_the_entry():
    model = FxCostModel(max_spread_pips=Decimal("1"))
    result = simulate_fx(
        _dsl(entry=LONG_RULE), _bars(TUESDAY, LONG_DAY), _config(cost_model=model), start_ts=TUESDAY
    )
    assert result.trades == [] and "above the limit" in result.skipped[0].reason
    assert result.final_equity == Decimal("100000")


def test_the_size_is_capped_by_margin_and_by_max_lots():
    dsl = _dsl(entry=LONG_RULE, sizing=("fixed_qty", "10"))
    small = _config(initial_capital=Decimal("1000"), leverage=Decimal("30"))
    (trade,) = simulate_fx(dsl, _bars(TUESDAY, LONG_DAY), small, start_ts=TUESDAY).trades
    assert trade.lots == Decimal("0.27")  # 1,000 x 30 / 108,010 a lot
    assert trade.margin <= Decimal("1000")
    capped = _config(max_lots=Decimal("0.5"))
    (trade,) = simulate_fx(dsl, _bars(TUESDAY, LONG_DAY), capped, start_ts=TUESDAY).trades
    assert trade.lots == Decimal("0.50")
    tiny = _config(initial_capital=Decimal("10"), leverage=Decimal("1"))
    result = simulate_fx(dsl, _bars(TUESDAY, LONG_DAY), tiny, start_ts=TUESDAY)
    assert result.trades == [] and "below 0.01 lots" in result.skipped[0].reason


def test_a_position_is_stopped_out_when_equity_falls_below_the_margin_level():
    rows = [
        LONG_DAY[0],
        ("1.0800", "1.0802", "1.0799", "1.0800"),
        ("1.0800", "1.0801", "1.0780", "1.0785"),  # 20 pips down on 4 lots: 800 of 1,000 lost
        ("1.0785", "1.0790", "1.0780", "1.0785"),
        ("1.0785", "1.0790", "1.0700", "1.0785"),
    ]
    dsl = _dsl(
        entry=_group("close", "<", "9"),
        sizing=("fixed_qty", "4"),
        stop=("percent", "50"),
        target=None,
    )
    cfg = _config(initial_capital=Decimal("1000"), leverage=Decimal("500"))
    result = simulate_fx(dsl, _bars(TUESDAY, rows), cfg, start_ts=TUESDAY)
    (trade,) = result.trades  # no new entry after a stop out
    assert result.stopped_out and trade.exit_reason.startswith("stop out")
    assert trade.exit_price == Decimal("1.0779")  # the bid low of that bar
    assert result.final_equity == Decimal("120.0")


def test_bars_before_the_start_only_warm_up_and_no_fill_precedes_its_signal():
    bars = _bars(TUESDAY, [LONG_DAY[0]] * 3 + LONG_DAY)
    start = bars[3].ts
    result = simulate_fx(_dsl(entry=LONG_RULE), bars, _config(), start_ts=start)
    assert result.equity[0][0] == start
    assert result.trades[0].entry_ts == bars[4].ts
    shorter = simulate_fx(_dsl(entry=LONG_RULE), bars[:5], _config(), start_ts=start)
    assert shorter.trades[0].entry_ts == bars[4].ts  # the same decision without the later bars
    assert shorter.trades[0].entry_price == result.trades[0].entry_price


# ------------------------------------------------------------------ stored runs


def _pair(db, symbol="EURUSD") -> Instrument:
    ensure_pairs(db)
    return next(i for i, _ in list_pairs(db) if i.symbol == symbol)


def _stored_dsl(**context) -> dict:
    doc = _dsl(
        entry=_group("close", ">", "0"),
        sizing=("risk_per_trade", "1"),
        stop=("percent", "0.3"),
        target=("rr", "2"),
        context=context or None,
        version="1.4" if context else None,
    )
    return doc.model_dump(mode="json", exclude_none=True)


def _run(client, headers, version_id, instrument_id, **fx):
    return client.post(
        f"{API}/backtests",
        json={
            "strategy_version_id": version_id,
            "instrument_id": instrument_id,
            "from_ts": "2020-01-01T00:00:00Z",
            "to_ts": "2100-01-01T00:00:00Z",
            "initial_capital": "500000",
            **({"fx": fx} if fx else {}),
        },
        headers=headers,
    )


def test_a_forex_run_is_stored_reproducible_and_itemises_forex_costs(client, auth_headers, db):
    eurusd = _pair(db)
    version_id = _version(client, auth_headers, _stored_dsl())
    options = dict(
        account_currency="INR",
        leverage="50",
        cost_model={"commission_per_lot": "3.5", "swap_long_pips": "-0.6"},
    )
    first = _run(client, auth_headers, version_id, eurusd.id, **options)
    assert first.status_code == 200, first.text
    body = first.json()
    again = _run(client, auth_headers, version_id, eurusd.id, **options).json()
    assert body["result_sha256"] == again["result_sha256"]
    other = _run(
        client, auth_headers, version_id, eurusd.id, **{**options, "leverage": "20"}
    ).json()
    assert other["result_sha256"] != body["result_sha256"]

    assert body["config"]["account_currency"] == "INR" and body["config"]["symbol"] == "EURUSD"
    assert body["cost_model"]["model_id"] == "fx_sim_v1" and body["cost_model"]["model_hash"]
    assert body["data_snapshot"]["data_source"] == "fx_synthetic"
    costs = body["costs_itemized"]
    assert set(costs) == {"commission", "swap", "total", "spread", "slippage", "total_with_spread"}
    assert Decimal(costs["total"]) == Decimal(costs["commission"]) + Decimal(costs["swap"])
    metrics = body["metrics"]
    assert metrics["number_of_trades"] > 0 and Decimal(costs["spread"]) > 0
    # Each figure is rounded to two places on its own, so the identities hold to one unit.
    cent = Decimal("0.01")
    net, gross = Decimal(metrics["net_pnl"]), Decimal(metrics["gross_pnl"])
    assert abs(net - (gross - Decimal(metrics["total_costs"]))) <= cent
    assert abs(Decimal(metrics["final_equity"]) - (Decimal("500000") + net)) <= cent

    trades = client.get(f"{API}/backtests/{body['id']}/trades", headers=auth_headers).json()
    assert len(trades) == metrics["number_of_trades"] and trades[0]["qty"] % 1000 == 0


def test_forex_options_and_rules_are_refused_where_they_do_not_belong(
    client, auth_headers, db, instrument
):
    eurusd = _pair(db)
    plain = _version(client, auth_headers, _stored_dsl())
    sessions = _version(client, auth_headers, _stored_dsl(market_sessions=["london", "new_york"]))
    assert _run(client, auth_headers, sessions, eurusd.id).status_code == 200
    on_stock = _run(client, auth_headers, sessions, instrument.id)
    assert on_stock.status_code == 422 and "Forex market sessions" in on_stock.text
    assert _run(client, auth_headers, plain, instrument.id, leverage="10").status_code == 422
    for bad in (
        {"leverage": "0"},
        {"leverage": 12.5},
        {"margin": "1"},
        {"account_currency": "RUPEE"},
    ):
        assert _run(client, auth_headers, plain, eurusd.id, **bad).status_code == 422
    no_rate = _run(client, auth_headers, plain, eurusd.id, account_currency="SEK")
    assert no_rate.status_code == 422 and "no rate to convert" in no_rate.text
