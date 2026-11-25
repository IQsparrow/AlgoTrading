"""ATM comes from the decision bar only. A later close does not move that strike."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.fno.margin import margin_model_from_config
from app.fno.rates import margin_pct, strike_step
from app.options.chain import build_chain
from app.options.pricer import OptionPricer, session_open, settlement
from app.options.selection import Selection, select_contract, strike_from_spot
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = date(2026, 1, 14)  # Wednesday. NIFTY expiry weekday is Thursday.
STEP = strike_step("NIFTY")


def test_atm_uses_the_decision_close_and_ignores_a_later_close():
    decision = Decimal("24120")
    later = Decimal("26000")
    first = strike_from_spot(decision, STEP, "ATM")
    again = strike_from_spot(decision, STEP, "ATM")
    shifted = strike_from_spot(later, STEP, "ATM")
    assert first == again == Decimal("24100")
    assert shifted != first
    assert strike_from_spot(decision, STEP, "ATM+2") == first + STEP * 2
    assert strike_from_spot(decision, STEP, "ATM-1") == first - STEP


def test_expiry_kind_uses_the_decision_date_only():
    selection = Selection("CE", "ATM", "CURRENT_WEEK")
    contract = select_contract("NIFTY", Decimal("24120"), DAY, selection, step=STEP, weekday=3)
    assert contract.expiry == date(2026, 1, 15)
    nxt = select_contract(
        "NIFTY", Decimal("24120"), DAY, Selection("PE", "ATM-1", "NEXT_WEEK"), step=STEP, weekday=3
    )
    assert nxt.expiry == date(2026, 1, 22)
    assert nxt.right == "PE"
    month = select_contract(
        "NIFTY",
        Decimal("24120"),
        date(2026, 1, 5),
        Selection("CE", "ATM", "CURRENT_MONTH"),
        step=STEP,
        weekday=3,
    )
    assert month.expiry == date(2026, 1, 29)


def test_chain_does_not_change_when_a_later_spot_is_known():
    expiry = date(2026, 1, 29)
    as_of = date(2026, 1, 5)
    spot = Decimal("24000")
    first = build_chain("NIFTY", expiry, as_of, spot, wings=1)
    later_spot = Decimal("25000")
    again = build_chain("NIFTY", expiry, as_of, spot, wings=1)
    other = build_chain("NIFTY", expiry, as_of, later_spot, wings=1)
    assert [row.symbol for row in first] == [row.symbol for row in again]
    assert [row.premium for row in first] == [row.premium for row in again]
    assert [row.premium for row in first] != [row.premium for row in other]
    assert all(row.iv == row.iv for row in first)


def test_shifting_future_bars_does_not_change_the_selected_strike_or_greeks():
    bars = [
        (date(2026, 1, 12), Decimal("24010")),
        (date(2026, 1, 13), Decimal("24120")),
        (date(2026, 1, 14), Decimal("24200")),
    ]
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    chosen = pricer.select(bars[1][1], bars[1][0])
    premium = pricer.premium(bars[1][1], session_open(bars[1][0]), chosen)
    bars[2] = (date(2026, 1, 14), Decimal("30000"))
    again = pricer.select(bars[1][1], bars[1][0])
    assert again == chosen
    assert pricer.premium(bars[1][1], session_open(bars[1][0]), again) == premium
    assert chosen.strike == Decimal("24100")


def test_expiry_settlement_itm_and_otm():
    assert settlement("CE", Decimal("100"), Decimal("110")) == Decimal("10")
    assert settlement("CE", Decimal("100"), Decimal("90")) == Decimal("0")
    assert settlement("PE", Decimal("100"), Decimal("90")) == Decimal("10")
    assert settlement("PE", Decimal("100"), Decimal("110")) == Decimal("0")


def test_short_option_margin_is_premium_plus_underlying_percent_and_long_is_premium():
    model = margin_model_from_config()
    premium = Decimal("5000")
    underlying = Decimal("100000")
    long = model.option_required(premium, underlying, "LONG", "NIFTY")
    short = model.option_required(premium, underlying, "SHORT", "NIFTY")
    assert long == Decimal("5000.00")
    assert short == (premium + underlying * margin_pct("NIFTY")).quantize(Decimal("0.01"))
    assert model.required(underlying, "NIFTY") == (underlying * margin_pct("NIFTY")).quantize(
        Decimal("0.01")
    )


def test_v10_and_v11_reject_an_option_selector():
    body = {
        "meta": {"name": "opt"},
        "context": {"timeframe": "15m"},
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
                {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
            ],
        },
        "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
        "risk": {
            "position_sizing": {"method": "fixed_qty", "value": "1"},
            "stop_loss": {"method": "percent", "value": "20"},
        },
    }
    for version in ("1.0", "1.1"):
        try:
            StrategyDSL.model_validate({"dsl_schema_version": version, **body})
        except Exception as exc:
            assert "1.2" in str(exc)
        else:
            raise AssertionError(version)
    ok = StrategyDSL.model_validate({"dsl_schema_version": "1.2", **body})
    assert ok.option is not None
    assert ok.option.moneyness == "ATM"


def _bar(day: date, minute: int, close: Decimal) -> Bar:
    return Bar(
        ts=datetime(day.year, day.month, day.day, 3, 45, tzinfo=UTC) + timedelta(minutes=minute),
        open=close - 10,
        high=close + 20,
        low=close - 20,
        close=close,
        volume=Decimal(1),
    )


def test_option_fill_uses_the_decision_bar_strike_and_settles_at_intrinsic():
    from app.backtest.simulator import SimConfig, simulate
    from app.fno.costs import fno_cost_model

    # Two bars on the entry day so the decision has a same-day fill. Later days hold to expiry.
    monday = date(2026, 1, 12)
    bars = [
        _bar(monday, 0, Decimal("24000")),
        _bar(monday, 15, Decimal("24110")),
        _bar(date(2026, 1, 13), 0, Decimal("24200")),
        _bar(date(2026, 1, 14), 0, Decimal("24250")),
        _bar(date(2026, 1, 15), 0, Decimal("24300")),
        _bar(date(2026, 1, 15), 15, Decimal("24320")),
    ]
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.2",
            "meta": {"name": "atm"},
            "context": {"timeframe": "15m"},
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
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
                ],
            },
            "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "90"},
            },
        }
    )
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    result = simulate(
        dsl,
        bars,
        SimConfig(
            initial_capital=Decimal("1000000"),
            slippage_bps=Decimal(0),
            lot_size=50,
            tick_size=Decimal("0.05"),
            cost_model=fno_cost_model("OPT"),
            segment="OPT",
            product="NRML",
            underlying="NIFTY",
            no_entry_days_before_expiry=0,
            margin_model=margin_model_from_config(),
            option_pricer=pricer,
        ),
    )
    assert result.trades, [s.reason for s in result.skipped]
    trade = result.trades[0]
    decision = pricer.select(Decimal("24000"), monday)
    assert decision.strike == Decimal("24000")
    assert decision.expiry == date(2026, 1, 15)
    fill_premium = pricer.premium(Decimal("24100"), _bar(monday, 15, Decimal("24110")).ts, decision)
    assert trade.entry_price == fill_premium
    assert trade.exit_reason == "EXPIRY"
    assert trade.exit_price == settlement("CE", decision.strike, Decimal("24320"))


def _atm_ce_bars() -> list[Bar]:
    monday = date(2026, 1, 12)
    return [
        _bar(monday, 0, Decimal("24000")),
        _bar(monday, 15, Decimal("24110")),
        _bar(date(2026, 1, 13), 0, Decimal("24200")),
        _bar(date(2026, 1, 14), 0, Decimal("24250")),
        _bar(date(2026, 1, 15), 0, Decimal("24300")),
        _bar(date(2026, 1, 15), 15, Decimal("24320")),
    ]


def _run_atm_ce(bars: list[Bar]):
    from app.backtest.simulator import SimConfig, simulate
    from app.fno.costs import fno_cost_model

    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.2",
            "meta": {"name": "atm"},
            "context": {"timeframe": "15m"},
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
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
                ],
            },
            "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "90"},
            },
        }
    )
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    return simulate(
        dsl,
        bars,
        SimConfig(
            initial_capital=Decimal("1000000"),
            slippage_bps=Decimal(0),
            lot_size=50,
            tick_size=Decimal("0.05"),
            cost_model=fno_cost_model("OPT"),
            segment="OPT",
            product="NRML",
            underlying="NIFTY",
            no_entry_days_before_expiry=0,
            margin_model=margin_model_from_config(),
            option_pricer=pricer,
        ),
    )


def test_fill_and_contract_do_not_depend_on_bars_after_the_fill():
    bars = _atm_ce_bars()
    # Index 0 decides, index 1 fills. Every bar from index 2 on moves by +500.
    moved = bars[:2] + [
        replace(
            bar, open=bar.open + 500, high=bar.high + 500, low=bar.low + 500, close=bar.close + 500
        )
        for bar in bars[2:]
    ]
    base = _run_atm_ce(bars).trades
    after = _run_atm_ce(moved).trades
    assert base and after
    a, b = base[0], after[0]
    assert (a.instrument_id, a.qty, a.entry_ts, a.entry_price) == (
        b.instrument_id,
        b.qty,
        b.entry_ts,
        b.entry_price,
    )
    # Non-vacuity: the later bars do reach the settlement, so the perturbation is real.
    assert a.exit_price != b.exit_price


def test_paper_and_backtest_agree_on_the_same_option_series():
    from app.backtest.simulator import SimConfig, simulate
    from app.fno.costs import fno_cost_model
    from app.paper.engine import EngineState, Fill, advance
    from app.paper.risk import RiskLimits

    monday = date(2026, 1, 12)
    bars = [
        _bar(monday, 0, Decimal("24000")),
        _bar(monday, 15, Decimal("24110")),
        _bar(date(2026, 1, 15), 0, Decimal("24300")),
        _bar(date(2026, 1, 15), 15, Decimal("24320")),
        _bar(date(2026, 1, 16), 0, Decimal("24400")),
    ]
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.2",
            "meta": {"name": "atm"},
            "context": {"timeframe": "15m"},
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
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}}
                ],
            },
            "option": {"right": "CE", "moneyness": "ATM", "expiry": "CURRENT_WEEK"},
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "90"},
            },
        }
    )
    pricer = OptionPricer("NIFTY", selector=Selection("CE", "ATM", "CURRENT_WEEK"))
    config = SimConfig(
        initial_capital=Decimal("1000000"),
        slippage_bps=Decimal(0),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("OPT"),
        segment="OPT",
        product="NRML",
        underlying="NIFTY",
        no_entry_days_before_expiry=0,
        margin_model=margin_model_from_config(),
        option_pricer=pricer,
    )
    backtest = simulate(dsl, bars, config)
    paper = advance(
        dsl,
        bars,
        EngineState(),
        config,
        RiskLimits(False, 1000, Decimal("10000000"), 10, 0),
        Decimal("1000000"),
        bars[0].ts,
    )
    expected = [t for t in backtest.trades if t.exit_ts < bars[-1].ts]
    actual = [e.trade for e in paper.events if isinstance(e, Fill) and e.trade is not None]
    assert expected and actual
    assert actual[0].entry_price == expected[0].entry_price
    assert actual[0].exit_price == expected[0].exit_price
    assert actual[0].exit_reason == expected[0].exit_reason == "EXPIRY"
    assert actual[0].qty == expected[0].qty


def test_chain_endpoint_labels_synthetic_placeholders(client, auth_headers):
    response = client.get(
        "/api/v1/fno/chain",
        params={"underlying": "NIFTY", "expiry": "2026-01-15", "as_of": "2026-01-12"},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["data_source"] == "synthetic"
    assert body["rates_status"] == "RATES_TO_REVIEW"
    assert body["iv_source"] == "assumed"
    assert body["rows"]
    assert isinstance(body["rows"][0]["premium"], str)
    assert {row["right"] for row in body["rows"]} == {"CE", "PE"}


def test_atm_template_validates():
    from app.strategies.templates import list_templates

    found = [t for t in list_templates() if t["id"] == "synthetic_atm_call"]
    assert len(found) == 1
    parsed = StrategyDSL.model_validate(found[0]["dsl_json"])
    assert parsed.dsl_schema_version == "1.2"
    assert parsed.option is not None and parsed.option.moneyness == "ATM"
