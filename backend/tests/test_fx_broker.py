"""Forex backtest on a broker symbol (docs/29 section 11.4, D130): profit by calculation mode,
swap by swap mode, the triple night, the refusals and the conversion rule. Every expected number
is worked by hand in the comment beside it. Decimal only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.backtest.simulator import SimulationError
from app.fx.backtest import FxBar, FxSimConfig, simulate_fx
from app.fx.broker import (
    BrokerSymbolRefused,
    BrokerTerms,
    mode_refusal,
    terms_from_symbol,
)
from app.fx.broker_backtest import BrokerConversion
from app.fx.costs import FxCostModel, swap_nights
from app.fx.math import PairTerms
from tests.test_fx_backtest import HOUR, TUESDAY, _dsl, _group

D = Decimal
ALWAYS = _group("close", ">", "0")
WEDNESDAY_NOON_NY = datetime(2026, 11, 25, 15, 0, tzinfo=UTC)  # 10:00 New York (UTC-5)
BAR = timedelta(hours=1)


def terms(**over) -> BrokerTerms:
    """EURUSD-like by default: 5 digits, a lot is 100,000 units, profit in USD, account USD."""
    base = dict(
        name="EURUSD.m",
        digits=5,
        point=D("0.00001"),
        contract_size=D("100000"),
        tick_size=D("0.00001"),
        tick_value=D("1"),
        volume_min=D("0.01"),
        volume_max=D("100"),
        volume_step=D("0.01"),
        currency_base="EUR",
        currency_profit="USD",
        currency_margin="EUR",
        calc_mode=0,
        swap_mode=1,
        swap_long=D("-6.5"),
        swap_short=D("1.2"),
        deposit_currency="USD",
        sessions={},
    )
    return BrokerTerms(**{**base, **over})


def config(t: BrokerTerms, **over) -> FxSimConfig:
    base = dict(
        terms=PairTerms(t.name, t.currency_base, t.currency_profit, t.pip_size, t.contract_size),
        account_ccy="USD",
        initial_capital=D("100000"),
        cost_model=FxCostModel(),
        typical_spread_pips=D("0"),
        tick=t.point,
        interval=HOUR,
        broker=t,
    )
    return FxSimConfig(**{**base, **over})


def bars(start: datetime, rows, spread: str | None) -> list[FxBar]:
    out, ts = [], start
    for o, h, low, c in rows:
        out.append(
            FxBar(
                ts,
                D(o),
                D(h),
                D(low),
                D(c),
                D(100),
                None if spread is None else D(spread),
            )
        )
        ts += HOUR
    return out


def one_trade(result):
    """The first trade: an always-true entry rule opens again after the exit, which the checks
    here do not look at."""
    assert result.trades
    return result.trades[0]


# ------------------------------------------------------------------ the modes the app can read


def test_the_modes_match_what_the_demo_broker_reports():
    # Stored symbols of the owner's demo account: crypto, shares and oil report 2 (CFD), indices
    # 3 (CFDINDEX), "Forex Exotic" 5 (FOREX_NO_LEVERAGE), forex and metals 0 (FOREX).
    from app.fx import broker

    assert (broker.CALC_FOREX, broker.CALC_FUTURES, broker.CALC_CFD) == (0, 1, 2)
    assert (broker.CALC_CFDINDEX, broker.CALC_CFDLEVERAGE, broker.CALC_FOREX_NO_LEVERAGE) == (
        3,
        4,
        5,
    )
    assert mode_refusal(0, 1) is None and mode_refusal(1, 4) is None


# ------------------------------------------------------------------ profit by calculation mode

# A long of 1 lot filled at the ask 1.0801 (mid 1.0800 + half the 0.0002 spread) that hits its
# target at 1.0901: (1.0901 - 1.0801) x 100,000 x 1 = 1,000 USD. The spread cost is
# 0.0002 x 100,000 x 1 = 20 USD.
EURUSD_ROWS = [
    ("1.0800", "1.0802", "1.0798", "1.0800"),
    ("1.0800", "1.0810", "1.0799", "1.0808"),
    ("1.0808", "1.0905", "1.0806", "1.0900"),
    ("1.0900", "1.0902", "1.0898", "1.0900"),
]


def test_eurusd_like_forex_mode_profit_and_spread_cost():
    t = terms()
    result = simulate_fx(
        _dsl(entry=ALWAYS), bars(TUESDAY, EURUSD_ROWS, "0.0002"), config(t), start_ts=TUESDAY
    )
    trade = one_trade(result)
    assert trade.entry_price == D("1.0801") and trade.exit_price == D("1.0901")
    assert trade.exit_reason == "target hit" and trade.lots == D("1")
    assert trade.gross_pnl == D("1000") and trade.spread_cost == D("20")
    assert trade.nights == 0 and trade.swap == 0 and trade.net_pnl == D("1000")
    assert trade.pips == D("100")  # a pip is ten points on a 5-digit symbol


# XAUUSD-like: 2 digits, contract 100 oz, 0.5 lot. Mid 2000.00 with a 0.26 spread: the ask is
# 2000.13; target 10.00 away is 2010.13, reached by the bid (2012.00 - 0.13 = 2011.87).
# Profit (2010.13 - 2000.13) x 100 x 0.5 = 500 USD; spread cost 0.26 x 100 x 0.5 = 13 USD.
GOLD_ROWS = [
    ("2000.00", "2001.00", "1999.00", "2000.00"),
    ("2000.00", "2002.00", "1999.00", "2001.00"),
    ("2001.00", "2012.00", "2000.00", "2010.00"),
    ("2010.00", "2011.00", "2009.00", "2010.00"),
]


@pytest.mark.parametrize("calc_mode", [0, 2, 3, 4, 5])  # FOREX CFD CFDINDEX CFDLEVERAGE NOLEV
def test_gold_like_contract_size_modes_use_exit_minus_entry_times_contract_size_times_lots(
    calc_mode,
):
    t = terms(
        name="XAUUSD.m",
        digits=2,
        point=D("0.01"),
        contract_size=D("100"),
        tick_size=D("0.01"),
        currency_base="XAU",
        currency_margin="XAU",
        calc_mode=calc_mode,
        swap_mode=0,
        volume_max=D("50"),
    )
    dsl = _dsl(
        entry=ALWAYS, sizing=("fixed_qty", "0.5"), stop=("points", "30"), target=("points", "10")
    )
    result = simulate_fx(dsl, bars(TUESDAY, GOLD_ROWS, "0.26"), config(t), start_ts=TUESDAY)
    trade = one_trade(result)
    assert trade.entry_price == D("2000.13") and trade.exit_price == D("2010.13")
    assert trade.lots == D("0.5")
    assert trade.gross_pnl == D("500") and trade.spread_cost == D("13")
    assert trade.net_pnl == D("500")


# FUTURES: (exit - entry) / tick_size x tick_value x lots. Mid 5000.00, spread 0.50: the ask is
# 5000.25 and the target 10.00 away is 5010.25. 10.00 / 0.25 = 40 ticks x 12.5 x 2 lots = 1,000
# USD. The spread cost is 0.50 / 0.25 = 2 ticks x 12.5 x 2 = 50 USD. contract_size plays no part.
FUTURES_ROWS = [
    ("5000.00", "5001.00", "4999.00", "5000.00"),
    ("5000.00", "5002.00", "4999.00", "5001.00"),
    ("5001.00", "5020.00", "5000.00", "5010.00"),
    ("5010.00", "5011.00", "5009.00", "5010.00"),
]


def test_futures_mode_profit_uses_tick_size_and_tick_value():
    t = terms(
        name="ES.m",
        digits=2,
        point=D("0.01"),
        contract_size=D("50"),
        tick_size=D("0.25"),
        tick_value=D("12.5"),
        volume_min=D("1"),
        volume_max=D("10"),
        volume_step=D("1"),
        currency_base="USD",
        currency_margin="USD",
        calc_mode=1,
        swap_mode=0,
    )
    dsl = _dsl(
        entry=ALWAYS, sizing=("fixed_qty", "2"), stop=("points", "20"), target=("points", "10")
    )
    result = simulate_fx(dsl, bars(TUESDAY, FUTURES_ROWS, "0.50"), config(t), start_ts=TUESDAY)
    trade = one_trade(result)
    assert trade.entry_price == D("5000.25") and trade.exit_price == D("5010.25")
    assert trade.gross_pnl == D("1000") and trade.spread_cost == D("50")


def test_futures_tick_value_is_in_the_connections_currency_and_converted_to_the_account_currency():
    # Account EUR, connection USD: 1,000 USD at EURUSD 1.25 is 1,000 / 1.25 = 800 EUR.
    t = terms(
        name="ES.m", digits=2, point=D("0.01"), contract_size=D("50"), tick_size=D("0.25"),
        tick_value=D("12.5"), volume_min=D("1"), volume_max=D("10"), volume_step=D("1"),
        currency_base="USD", currency_margin="USD", calc_mode=1, swap_mode=0,
    )  # fmt: skip
    dsl = _dsl(
        entry=ALWAYS, sizing=("fixed_qty", "2"), stop=("points", "20"), target=("points", "10")
    )
    result = simulate_fx(
        dsl,
        bars(TUESDAY, FUTURES_ROWS, "0.50"),
        config(t, account_ccy="EUR"),
        start_ts=TUESDAY,
        rates_at=lambda _ts: {"EURUSD": D("1.25")},
    )
    assert one_trade(result).gross_pnl == D("800") and one_trade(result).spread_cost == D("40")


# USDJPY-like: profit is in JPY and converted to USD at the stored USDJPY price known at the
# trade time. Mid 150.000, spread 0.020: the ask is 150.010; the target 1.00 away is 151.010.
# Profit (151.010 - 150.010) x 100,000 = 100,000 JPY. The target is hit in bar 2, whose open price
# of USDJPY is 151: 100,000 / 151 USD. The spread cost is 0.020 x 100,000 = 2,000 JPY / 151.
JPY_ROWS = [
    ("150.000", "150.010", "149.990", "150.000"),
    ("150.000", "150.010", "149.990", "150.000"),
    ("150.000", "151.100", "149.990", "151.000"),
    ("151.000", "151.010", "150.990", "151.000"),
]


def test_usdjpy_like_profit_is_converted_at_the_rate_known_at_the_trade_time_never_later():
    t = terms(
        name="USDJPY.m",
        digits=3,
        point=D("0.001"),
        tick_size=D("0.001"),
        currency_base="USD",
        currency_profit="JPY",
        currency_margin="USD",
        swap_mode=0,
    )
    series = bars(TUESDAY, JPY_ROWS, "0.020")
    asked: list[datetime] = []

    def rates_at(ts: datetime):
        asked.append(ts)
        return {"USDJPY": D("150") if ts < series[2].ts else D("151")}

    dsl = _dsl(
        entry=ALWAYS, sizing=("fixed_qty", "1"), stop=("points", "0.50"), target=("points", "1.00")
    )
    result = simulate_fx(dsl, series, config(t), start_ts=TUESDAY, rates_at=rates_at)
    trade = one_trade(result)
    assert trade.entry_price == D("150.010") and trade.exit_price == D("151.010")
    assert trade.gross_pnl == D("100000") / D("151")
    assert trade.spread_cost == D("2000") / D("151")
    # The engine only ever asked for rates at or before the end of the last bar.
    assert max(asked) <= series[-1].ts + HOUR


# ------------------------------------------------------------------ swap by swap mode

# 1 lot bought at 16:00 UTC Wednesday and closed at 11:00 UTC Thursday (end of test) crosses
# Wednesday's rollover (17:00 New York = 22:00 UTC) only: three nights. The price is flat at mid
# 1.0800 with a 0.0002 spread, so the round trip loses the spread: bought 1.0801, sold 1.0799,
# (1.0799 - 1.0801) x 100,000 = -20 USD gross.
HOLD_ROWS = [("1.0800", "1.0800", "1.0800", "1.0800")] * 20


@pytest.mark.parametrize(
    ("swap_mode", "swap_long", "charged"),
    [
        (0, "-6.5", "0"),  # disabled
        (1, "-6.5", "19.5"),  # points: -6.5 x 0.00001 x 100,000 x 1 = -6.50 USD a night x 3
        (2, "-2", "6.6"),  # base currency: -2 EUR x 3 nights = 6 EUR x 1.10 = 6.60 USD
        (3, "-2", "6.6"),  # margin currency (EUR here): same
        (4, "-2", "6"),  # account currency: -2 USD x 3 nights
    ],
)
def test_swap_per_night_by_swap_mode_with_the_wednesday_triple(swap_mode, swap_long, charged):
    t = terms(swap_mode=swap_mode, swap_long=D(swap_long))
    series = bars(WEDNESDAY_NOON_NY, HOLD_ROWS, "0.0002")
    result = simulate_fx(
        _dsl(entry=ALWAYS, target=None),
        series,
        config(t),
        start_ts=WEDNESDAY_NOON_NY,
        rates_at=lambda _ts: {"EURUSD": D("1.10")},
    )
    assert len(result.trades) == 1
    trade = one_trade(result)
    assert trade.entry_ts == datetime(2026, 11, 25, 16, 0, tzinfo=UTC)
    assert trade.exit_ts == datetime(2026, 11, 26, 11, 0, tzinfo=UTC)
    assert trade.nights == 3  # nights held, whatever the swap mode charges for them
    assert trade.gross_pnl == D("-20") and trade.spread_cost == D("20")
    assert trade.swap == D(charged)
    assert trade.net_pnl == D("-20") - D(charged)


def test_a_night_through_any_other_rollover_is_one_night_and_wednesday_is_three():
    # Tuesday 12:00 to Wednesday 12:00 New York crosses Tuesday's rollover: 1 night.
    tuesday = datetime(2026, 11, 24, 17, 0, tzinfo=UTC)
    assert swap_nights(tuesday, tuesday + timedelta(hours=24)) == 1
    # Wednesday 12:00 to Thursday 12:00 New York crosses Wednesday's: 3 nights.
    assert swap_nights(tuesday + timedelta(hours=24), tuesday + timedelta(hours=48)) == 3
    # Thursday to Friday 12:00: 1 night; none when the trade never crosses 17:00 New York.
    assert swap_nights(tuesday + timedelta(hours=48), tuesday + timedelta(hours=72)) == 1
    assert swap_nights(tuesday, tuesday + timedelta(hours=3)) == 0


def test_a_short_earns_the_positive_swap_and_a_long_pays_the_negative_one():
    t = terms(swap_mode=1, swap_long=D("-6.5"), swap_short=D("1.2"))
    # 1.2 x 0.00001 x 100,000 x 2 lots = 2.40 USD a night credited; -6.5 x 1 x 2 = -13 charged.
    assert t.swap_credit(long=False, lots=D("2")) == (D("2.4"), "USD")
    assert t.swap_credit(long=True, lots=D("2")) == (D("-13.0"), "USD")


def _hold(swap_mode: int, swap_long: str, swap_short: str = "0"):
    """One long of 1 lot held from Wednesday 10:00 to Thursday 06:00 New York (3 nights) on a flat
    mid 1.0800 with a 0.0002 spread: filled at 1.0801, closed at 1.0799, gross -20 USD."""
    t = terms(swap_mode=swap_mode, swap_long=D(swap_long), swap_short=D(swap_short))
    result = simulate_fx(
        _dsl(entry=ALWAYS, target=None),
        bars(WEDNESDAY_NOON_NY, HOLD_ROWS, "0.0002"),
        config(t),
        start_ts=WEDNESDAY_NOON_NY,
        rates_at=lambda _ts: {"EURUSD": D("1.10")},
    )
    trade = one_trade(result)
    assert trade.nights == 3 and trade.gross_pnl == D("-20")
    return trade


def test_a_buy_pays_a_negative_swap_and_earns_a_positive_one():
    # Swap is stored as a charge on the trade: positive = money paid, negative = a credit.
    # Points mode: 6.5 x 0.00001 x 100,000 x 1 lot = 6.50 USD a night x 3 nights = 19.50 USD.
    none = _hold(1, "0")
    pays = _hold(1, "-6.5")
    earns = _hold(1, "6.5")
    assert none.swap == D("0") and none.net_pnl == D("-20")
    assert pays.swap == D("19.5") and pays.net_pnl == D("-39.5")  # -20 - 19.50: LOWER
    assert earns.swap == D("-19.5") and earns.net_pnl == D("-0.5")  # -20 + 19.50: HIGHER
    assert pays.net_pnl < none.net_pnl < earns.net_pnl


def test_interest_swap_modes_5_and_6_are_an_annual_rate_on_the_price_over_360_days():
    # Per night = price x contract_size x lots x (swap / 100) / 360, in the profit currency.
    # Mode 5, price 1.2000, a long of 2 lots at -6 %: 1.2 x 100,000 x 2 x -0.06 / 360 = -40 USD.
    t5 = terms(swap_mode=5, swap_long=D("-6"))
    assert t5.swap_credit(True, D("2"), price=D("1.2000")) == (D("-40"), "USD")
    # Mode 6 uses the open price, not the current one: a short of 1 lot opened at 1.0800 earning
    # +3.6 %: 1.08 x 100,000 x 1 x 0.036 / 360 = +10.80 USD, whatever the price is now.
    t6 = terms(swap_mode=6, swap_short=D("3.6"))
    credit = t6.swap_credit(False, D("1"), price=D("1.5"), entry_price=D("1.0800"))
    assert credit == (D("10.8"), "USD")
    # The currency is the profit currency (a JPY-profit symbol is charged in JPY).
    assert (
        terms(swap_mode=5, currency_profit="JPY").swap_credit(True, D("1"), price=D("100"))[1]
        == "JPY"
    )
    assert t5.swap_currency() == "USD"
    # No price, no guess.
    with pytest.raises(BrokerSymbolRefused, match="needs a price"):
        t5.swap_credit(True, D("1"))


def test_interest_swap_in_a_run_charges_three_nights_over_wednesday():
    # Mode 5 at -6 %, price when settled = exit mid 1.0800: 1.08 x 100,000 x 1 x 0.06 / 360
    # = 18 USD a night, x 3 nights = 54 USD, on top of the -20 gross: net -74.
    current = _hold(5, "-6")
    assert current.swap == D("54") and current.net_pnl == D("-74")
    # Mode 6 uses the fill price 1.0801: 1.0801 x 100,000 x 0.06 / 360 = 18.00166.. a night;
    # x 3 nights = 6,480.6 / 120 = 54.005 USD, net -74.005.
    opened = _hold(6, "-6")
    cents = D("0.000001")  # the engine keeps full Decimal precision; compare to 6 places
    assert opened.swap.quantize(cents) == D("54.005")
    assert opened.net_pnl.quantize(cents) == D("-74.005")
    # A positive rate is a credit and raises the result: -20 + 54 = +34.
    credited = _hold(5, "6")
    assert credited.swap == D("-54") and credited.net_pnl == D("34")


def test_swap_currency_follows_the_mode():
    assert terms(swap_mode=2, swap_long=D("-2")).swap_credit(True, D("1")) == (D("-2"), "EUR")
    assert terms(swap_mode=3, currency_margin="GBP").swap_credit(True, D("1"))[1] == "GBP"
    assert terms(swap_mode=4).swap_credit(True, D("1"))[1] == "USD"
    assert terms(swap_mode=0).swap_currency() is None


# ------------------------------------------------------------------ sizes


def test_lots_round_down_on_the_volume_step_from_the_minimum_and_stop_at_the_maximum():
    t = terms(volume_min=D("0.5"), volume_step=D("0.5"), volume_max=D("3"))
    assert t.round_lots(D("0.49")) == D("0")  # below the minimum: refused by the caller
    assert t.round_lots(D("1.49")) == D("1.0")
    assert t.round_lots(D("99")) == D("3.0")
    assert terms().round_lots(D("0.019")) == D("0.01")


# ------------------------------------------------------------------ refusals


def test_an_unknown_calculation_mode_is_refused_by_name():
    with pytest.raises(BrokerSymbolRefused, match=r"calculation mode 32 is not supported"):
        terms(calc_mode=32)
    assert "calculation mode 32" in (mode_refusal(32, 1) or "")


def test_an_unknown_swap_mode_is_refused_by_name():
    # 5 and 6 (annual interest) are supported; 7 and 8 (the "reopen" modes) are not.
    assert mode_refusal(0, 5) is None and mode_refusal(0, 6) is None
    with pytest.raises(BrokerSymbolRefused, match=r"swap mode 7 is not supported"):
        terms(swap_mode=7)
    with pytest.raises(BrokerSymbolRefused, match=r"swap mode 8 is not supported"):
        terms(swap_mode=8)
    assert "swap mode 7" in (mode_refusal(0, 7) or "")
    assert "swap mode 8" in (mode_refusal(0, 8) or "")


def test_a_symbol_with_a_missing_setting_is_refused_not_guessed():
    with pytest.raises(BrokerSymbolRefused, match="contract_size"):
        terms(contract_size=D("0"))
    with pytest.raises(BrokerSymbolRefused, match="tick_value"):
        terms(calc_mode=1, tick_value=D("0"))


def test_a_bar_without_a_spread_stops_the_run():
    series = bars(TUESDAY, EURUSD_ROWS, None)
    with pytest.raises(SimulationError, match="no stored spread"):
        simulate_fx(_dsl(entry=ALWAYS), series, config(terms()), start_ts=TUESDAY)


def test_terms_are_built_from_a_stored_symbol_row():
    row = SimpleNamespace(
        name="XAUUSD.m", digits=2, point=D("0.01"), contract_size=D("100"), tick_size=D("0.01"),
        tick_value=D("1"), volume_min=D("0.01"), volume_max=D("50"), volume_step=D("0.01"),
        currency_base="XAU", currency_profit="USD", currency_margin="XAU", calc_mode=0,
        swap_mode=1, swap_long=D("-71.04"), swap_short=D("-84.12"),
        sessions_json={"mon": [["01:00", "24:00"]]},
    )  # fmt: skip
    t = terms_from_symbol(row, "usd")
    assert t.deposit_currency == "USD" and t.sessions == {"mon": [["01:00", "24:00"]]}
    # -71.04 x 0.01 x 100 x 1 lot = -71.04 USD a night, as the Tools screen shows it.
    assert t.swap_credit(True, D("1")) == (D("-71.04"), "USD")
    assert t.public()["calc_mode_name"] == "FOREX" and t.public()["swap_mode_name"] == "POINTS"


# ------------------------------------------------------------------ conversion: no look-ahead


def _candle(ts: datetime, open_: str, close: str):
    return SimpleNamespace(ts_utc=ts, open=D(open_), close=D(close))


def test_the_conversion_price_is_the_latest_known_at_the_time_and_never_a_later_bar():
    quarter = timedelta(minutes=15)
    ten = datetime(2026, 11, 24, 10, 0, tzinfo=UTC)
    conv = BrokerConversion(quarter)
    conv.add(
        "USDJPY",
        "USDJPY.m",
        ("USD", "JPY"),
        [
            _candle(ten, "150", "151"),
            _candle(ten + quarter, "152", "153"),
            _candle(ten + 2 * quarter, "160", "170"),  # the bar after the trade: must not leak
        ],
    )
    # A bar that starts at the time gives its open (the close is not known until it ends).
    assert conv.at(ten + quarter) == {"USDJPY": D("152")}
    # Inside a bar: its open, not its close.
    assert conv.at(ten + timedelta(minutes=14)) == {"USDJPY": D("150")}
    assert conv.at(ten + timedelta(minutes=29)) == {"USDJPY": D("152")}
    # Once the bar has ended its close is known, but only if the next bar has not started.
    assert conv.at(ten + 3 * quarter) == {"USDJPY": D("170")}
    # Before the first bar there is no rate at all.
    assert conv.at(ten - timedelta(minutes=1)) == {}
    # A time inside the last bar never reads that bar's close.
    assert conv.at(ten + 2 * quarter + timedelta(minutes=14)) == {"USDJPY": D("160")}


def test_a_stale_conversion_series_is_not_covering():
    conv = BrokerConversion(timedelta(hours=1))
    start = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)
    conv.add("USDJPY", "USDJPY.m", ("USD", "JPY"), [_candle(start, "150", "151")])
    assert conv.covers("USDJPY", [start + timedelta(hours=5)]) is None
    late = start + timedelta(days=5)
    assert conv.covers("USDJPY", [late]) == late
    early = start - timedelta(hours=1)
    assert conv.covers("USDJPY", [early]) == early
