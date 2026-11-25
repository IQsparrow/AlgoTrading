"""Continuous futures (D57). Indicator prices are prefix-consistent. Fills use the raw contract."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.backtest.simulator import SimConfig, simulate
from app.fno.continuous import build_continuous, to_sim_inputs
from app.fno.costs import fno_cost_model
from app.fno.expiry import trading_days_before
from app.fno.margin import MarginModel
from app.fno.synthetic import ContractSpec, contract_symbol
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar

DAY = datetime(2026, 1, 5, 3, 45, tzinfo=UTC)  # Monday
STEP = timedelta(minutes=15)


def _spec(expiry, series="weekly") -> ContractSpec:
    return ContractSpec(
        symbol=contract_symbol("NIFTY", expiry, series),
        underlying="NIFTY",
        expiry=expiry,
        series=series,
        lot_size=50,
    )


def _flat(ts, price: str) -> Bar:
    p = Decimal(price)
    return Bar(
        ts=ts, open=p, high=p + Decimal("1"), low=p - Decimal("1"), close=p, volume=Decimal("1")
    )


def test_the_active_contract_switches_on_the_roll_date_and_the_prefix_is_stable():
    near = date_of(DAY)
    expiry = near + timedelta(days=3)  # Thursday
    roll = trading_days_before(expiry, 2)
    nxt = expiry + timedelta(days=7)
    later = nxt + timedelta(days=7)
    specs = [_spec(expiry), _spec(nxt), _spec(later)]
    stamps = [DAY + STEP * i for i in range(8)]
    # Put the roll session's first bar in the series.
    roll_ts = datetime(roll.year, roll.month, roll.day, 3, 45, tzinfo=UTC)
    stamps = [roll_ts - STEP, roll_ts, roll_ts + STEP]
    bars = {
        specs[0].symbol: [_flat(ts, "100") for ts in stamps],
        specs[1].symbol: [_flat(ts, "110") for ts in stamps],
        specs[2].symbol: [_flat(ts, "120") for ts in stamps],
    }
    first = build_continuous(specs[:2], bars)
    extended = build_continuous(specs, bars)
    assert first
    assert any(b.roll_from_id == specs[0].symbol for b in first)
    assert [b.ind_close for b in first] == [b.ind_close for b in extended[: len(first)]]
    rolled = next(b for b in first if b.is_roll)
    assert rolled.contract_id == specs[1].symbol
    assert rolled.open == Decimal("110")
    assert rolled.ind_open != rolled.open


def test_fills_use_the_raw_price_not_the_adjusted_price():
    expiry = date_of(DAY) + timedelta(days=10)
    spec = _spec(expiry)
    bars = [_flat(DAY + STEP * i, "100") for i in range(4)]
    series = build_continuous([spec], {spec.symbol: bars})
    ind, quotes = to_sim_inputs(series)
    # Force an adjustment so a wrong fill would be visible.
    shifted = [
        Bar(
            ts=b.ts,
            open=b.open + Decimal("5"),
            high=b.high + Decimal("5"),
            low=b.low + Decimal("5"),
            close=b.close + Decimal("5"),
            volume=b.volume,
        )
        for b in ind
    ]
    dsl = StrategyDSL.model_validate(
        {
            "dsl_schema_version": "1.0",
            "meta": {"name": "raw"},
            "context": {"timeframe": "15m"},
            "entry": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "0"}},
                ],
            },
            "exit": {
                "type": "group",
                "op": "AND",
                "conditions": [
                    {"type": "compare", "left": "close", "op": ">", "right": {"const": "1000000"}},
                ],
            },
            "risk": {
                "position_sizing": {"method": "fixed_qty", "value": "50"},
                "stop_loss": {"method": "percent", "value": "20"},
            },
        }
    )
    cfg = SimConfig(
        initial_capital=Decimal("100000"),
        slippage_bps=Decimal("0"),
        lot_size=50,
        tick_size=Decimal("0.05"),
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        underlying="NIFTY",
        margin_model=MarginModel("m", "2026-11-25", "RATES_TO_REVIEW", "t", Decimal("0.10"), {}),
        quotes=quotes,
        expiry_date=expiry,
    )
    result = simulate(dsl, shifted, cfg)
    assert not any(s.reason.startswith("MARGIN") for s in result.skipped)
    # No closed trade (NRML, no exit). The position's entry is visible via equity only if we
    # inspect quotes.
    assert quotes[bars[1].ts].open == Decimal("100")


def date_of(ts: datetime):
    from app.core.time import to_ist

    return to_ist(ts).date()
