"""Prepare a Forex backtest (docs/17 P2.5). The run uses the same tables and report layout as an
Indian backtest, with Forex cost lines and sizes in lots; `app.backtest.service` stores it."""

from __future__ import annotations

import bisect
import hashlib
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backtest.metrics import compute_metrics
from app.backtest.service import (
    BacktestParams,
    BacktestRefused,
    Executed,
    PreparedRun,
    _quality_gate,
)
from app.backtest.simulator import SimulationError
from app.core.errors import ValidationError
from app.core.money import money, price
from app.core.time import as_utc, now_utc
from app.data.broker_history import bar_source
from app.data.provision import ensure_market_data
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import Candle, Instrument, StrategyVersion
from app.fx import FX_BADGE
from app.fx.backtest import LONG, FxBar, FxSimConfig, FxSimResult, FxTrade, simulate_fx
from app.fx.costs import FxCostModel
from app.fx.math import PairTerms, Rates, conversion_rate
from app.fx.pairs import list_pairs, pair_for
from app.fx.service import terms_of
from app.strategies.checks_v15 import refuse_backtest_only, refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.orderflow import refuse_orderflow

OPTION_KEYS = {
    "account_currency",
    "leverage",
    "max_lots",
    "flatten_before_weekend",
    "stop_out_level",
    "cost_model",
}
DEFAULT_ACCOUNT_CCY = "USD"
DEFAULT_LEVERAGE = Decimal("30")
MAX_LEVERAGE = Decimal("500")
WEEK_SECONDS = Decimal(5 * 24 * 3600)  # the market trades five 24-hour days a week
WEEKS_PER_YEAR = Decimal("52")


def _number(name: str, raw: Any) -> Decimal:
    if isinstance(raw, (float, bool)) or raw is None:
        raise ValidationError(f"{name} must be a string or whole number, not a float")
    try:
        value = Decimal(str(raw))
    except ArithmeticError:
        raise ValidationError(f"{name} is not a number") from None
    if not value.is_finite():
        raise ValidationError(f"{name} is not a number")
    return value


def _options(
    raw: dict[str, Any] | None,
    *,
    default_currency: str = DEFAULT_ACCOUNT_CCY,
    default_leverage: Decimal = DEFAULT_LEVERAGE,
) -> dict[str, Any]:
    """Run options. A broker run passes its connection's account currency and leverage as the
    defaults (D130); the built-in pairs keep USD and 30."""
    data = raw or {}
    unknown = sorted(set(data) - OPTION_KEYS)
    if unknown:
        raise ValidationError("unknown Forex options", details={"fields": unknown})
    currency = str(data.get("account_currency", default_currency)).strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValidationError("account_currency must be a 3-letter code")
    leverage = _number("leverage", data.get("leverage", default_leverage))
    if not Decimal("1") <= leverage <= MAX_LEVERAGE:
        raise ValidationError(f"leverage must be between 1 and {MAX_LEVERAGE}")
    flatten = data.get("flatten_before_weekend", False)
    if not isinstance(flatten, bool):
        raise ValidationError("flatten_before_weekend must be true or false")
    model = data.get("cost_model", {})
    if not isinstance(model, dict):
        raise ValidationError("cost_model must be an object")
    return {
        "account_currency": currency,
        "leverage": leverage,
        "max_lots": None if data.get("max_lots") is None else _number("max_lots", data["max_lots"]),
        "flatten_before_weekend": flatten,
        "stop_out_level": _number("stop_out_level", data.get("stop_out_level", "0.5")),
        "cost_model": FxCostModel.from_dict(model),
    }


def _rows(db: Session, instrument_id: str, timeframe: str, to_ts: datetime) -> list[Candle]:
    return list(
        db.scalars(
            select(Candle)
            .where(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == timeframe,
                Candle.ts_utc <= as_utc(to_ts),
            )
            .order_by(Candle.ts_utc.asc())
        ).all()
    )


class _Conversion:
    """Mid prices of the other pairs over time, for converting profit to the account currency.
    `at(ts)` gives each pair's price known at `ts`: the open of its bar that starts at `ts`, or
    the close of its last bar that started earlier. Nothing later than `ts` is read."""

    def __init__(self) -> None:
        self.times: dict[str, list[datetime]] = {}
        self.opens: dict[str, list[Decimal]] = {}
        self.closes: dict[str, list[Decimal]] = {}
        self.digest = hashlib.sha256()

    def add(self, symbol: str, rows: list[Candle]) -> None:
        self.times[symbol] = [as_utc(r.ts_utc) for r in rows]
        self.opens[symbol] = [r.open for r in rows]
        self.closes[symbol] = [r.close for r in rows]
        for r in rows:
            line = f"{symbol},{as_utc(r.ts_utc).isoformat()},{r.open},{r.close}\n"
            self.digest.update(line.encode())

    def at(self, ts: datetime) -> Rates:
        rates: dict[str, Decimal] = {}
        for symbol, times in self.times.items():
            index = bisect.bisect_right(times, ts) - 1
            if index >= 0:
                same_bar = times[index] == ts
                rates[symbol] = (self.opens if same_bar else self.closes)[symbol][index]
        return rates


def _trade_report(seq: int, t: FxTrade) -> dict[str, Any]:
    return {
        "seq": seq,
        "qty": t.units,
        "lots": t.lots,
        "side": "BUY" if t.side == LONG else "SELL",
        "entry_ts": t.entry_ts,
        "entry_price": price(t.entry_price),
        "exit_ts": t.exit_ts,
        "exit_price": price(t.exit_price),
        "exit_reason": t.exit_reason,
        "pips": t.pips.quantize(Decimal("0.1")),
        "gross_pnl": money(t.gross_pnl),
        "costs": money(t.costs),
        "net_pnl": money(t.net_pnl),
        "mae": money(t.mae),
        "mfe": money(t.mfe),
        "margin": money(t.margin),
        "fx_costs": _trade_costs(t),
    }


def _trade_costs(t: FxTrade) -> dict[str, Any]:
    return {
        "commission": str(money(t.commission)),
        "swap": str(money(t.swap)),
        "nights": t.nights,
        "spread": str(money(t.spread_cost)),
        "slippage": str(money(t.slippage_cost)),
        "margin": str(money(t.margin)),
    }


def _costs_itemized(result: FxSimResult) -> dict[str, Decimal]:
    def total(name: str) -> Decimal:
        return money(sum((getattr(t, name) for t in result.trades), Decimal("0")))

    commission, swap = total("commission"), total("swap")
    spread, slippage = total("spread_cost"), total("slippage_cost")
    return {
        "commission": commission,
        "swap": swap,
        "total": money(commission + swap),  # charged on top of the fill prices
        "spread": spread,  # inside the fill prices, shown for information
        "slippage": slippage,
        "total_with_spread": money(commission + swap + spread + slippage),
    }


def prepare_fx_backtest(
    db: Session,
    params: BacktestParams,
    version: StrategyVersion,
    dsl: StrategyDSL,
    instrument: Instrument,
) -> PreparedRun:
    """Load the pair, the conversion pairs and the checks once. `execute` replays a rule document
    over them and stores nothing."""
    refuse_backtest_only(dsl, "the Forex simulator")
    refuse_signal_model(dsl, "the Forex simulator")
    refuse_orderflow(dsl, "the Forex simulator")
    options = _options(params.fx)
    account_ccy: str = options["account_currency"]
    model: FxCostModel = options["cost_model"]
    pair = pair_for(db, instrument)
    terms = terms_of(instrument, pair)
    timeframe = dsl.context.timeframe
    now = now_utc()
    from_ts = as_utc(params.from_ts)

    ensure_market_data(db, instrument, now)
    rows = _rows(db, instrument.id, timeframe, params.to_ts)
    flag_counts = _quality_gate(rows, from_ts)

    conversion = _Conversion()
    for other, _ in list_pairs(db):
        if other.id == instrument.id:
            continue
        ensure_market_data(db, other, now)
        conversion.add(other.symbol, _rows(db, other.id, timeframe, params.to_ts))
    first_in_range = next(r for r in rows if as_utc(r.ts_utc) >= from_ts)
    start_rates = {
        **conversion.at(as_utc(first_in_range.ts_utc)),
        terms.symbol: first_in_range.open,
    }
    try:
        for currency in {terms.base, terms.quote, model.commission_currency}:
            conversion_rate(currency, account_ccy, start_rates)
    except ValidationError as exc:
        raise BacktestRefused(
            f"{exc.message}: no stored pair gives that rate at the start of the test",
            details=exc.details,
        ) from exc

    bars = [
        FxBar(as_utc(r.ts_utc), r.open, r.high, r.low, r.close, r.volume, r.spread) for r in rows
    ]
    config = FxSimConfig(
        terms=terms,
        account_ccy=account_ccy,
        initial_capital=params.initial_capital,
        cost_model=model,
        typical_spread_pips=pair.typical_spread_pips,
        tick=instrument.tick_size,
        interval=timedelta(seconds=INTERVAL_SECONDS[timeframe]),
        leverage=options["leverage"],
        max_lots=options["max_lots"],
        flatten_before_weekend=options["flatten_before_weekend"],
        stop_out_level=options["stop_out_level"],
    )
    return assemble_run(
        params=params,
        version=version,
        dsl=dsl,
        instrument=instrument,
        rows=rows,
        bars=bars,
        flag_counts=flag_counts,
        timeframe=timeframe,
        model=model,
        account_ccy=account_ccy,
        terms=terms,
        config=config,
        conversion=conversion,
        source=bar_source(db, {instrument.id}, timeframe, instrument.data_source),
    )


def assemble_run(
    *,
    params: BacktestParams,
    version: StrategyVersion,
    dsl: StrategyDSL,
    instrument: Instrument,
    rows: list[Candle],
    bars: list[FxBar],
    flag_counts: dict[str, int],
    timeframe: str,
    model: FxCostModel,
    account_ccy: str,
    terms: PairTerms,
    config: FxSimConfig,
    conversion: Any,
    badge: str = FX_BADGE,
    snapshot_extra: dict[str, Any] | None = None,
    config_extra: dict[str, Any] | None = None,
    source: str = "",
) -> PreparedRun:
    """The data snapshot, the replay and the report of one Forex window. The built-in pairs and
    broker symbols (D130) share it; the extras name what only a broker run has (its symbol
    settings and conversion symbols), so the result hash covers them. `conversion` has `at(ts)`
    and a `digest` of the rate bars it holds."""
    from_ts = as_utc(params.from_ts)

    in_range = [r for r in rows if as_utc(r.ts_utc) >= from_ts]
    digest = hashlib.sha256()
    for r in rows:
        digest.update(
            f"{as_utc(r.ts_utc).isoformat()},{r.open},{r.high},{r.low},{r.close},{r.spread}\n".encode()
        )
    snapshot = {
        "candles_sha256": digest.hexdigest(),
        "conversion_sha256": conversion.digest.hexdigest(),
        "bars_loaded": len(rows),
        "warmup_bars": len(rows) - len(in_range),
        "bars_in_range": len(in_range),
        "first_ts": as_utc(in_range[0].ts_utc),
        "last_ts": as_utc(in_range[-1].ts_utc),
        "quality_gate": "PASSED",
        "quality_flag_counts": flag_counts,
        "data_source": instrument.data_source,
        **(snapshot_extra or {}),
    }
    seconds = INTERVAL_SECONDS[timeframe]
    bars_per_year = Decimal("260") if timeframe == "1d" else WEEK_SECONDS / seconds * WEEKS_PER_YEAR
    cost_json = {**model.to_dict(), "model_hash": model.version_hash()}

    def execute(variant: StrategyDSL) -> Executed:
        try:
            result = simulate_fx(variant, bars, config, start_ts=from_ts, rates_at=conversion.at)
        except (SimulationError, ValidationError) as exc:
            raise BacktestRefused(str(getattr(exc, "message", exc))) from exc
        report = {
            "market": "FX",
            "badge": badge,
            "config": {
                "strategy_version_id": params.strategy_version_id,
                "instrument_id": params.instrument_id,
                "symbol": instrument.symbol,
                "timeframe": timeframe,
                "from_ts": params.from_ts,
                "to_ts": params.to_ts,
                "initial_capital": money(params.initial_capital),
                "account_currency": account_ccy,
                "leverage": config.leverage,
                "max_lots": config.max_lots,
                "flatten_before_weekend": config.flatten_before_weekend,
                "stop_out_level": config.stop_out_level,
                "pip_size": terms.pip_size,
                "contract_size": terms.contract_size,
                "tick_size": config.tick,
                "lot_size": 1,
                "sizing_note": (
                    "fixed_qty is lots; percent_capital is position value as a percent of "
                    "equity; risk_per_trade is the percent of equity lost at the stop"
                ),
                **(config_extra or {}),
            },
            "cost_model": cost_json,
            "costs_itemized": _costs_itemized(result),
            "metrics": compute_metrics(result, params.initial_capital, seconds, bars_per_year),
            "trades": [_trade_report(i + 1, t) for i, t in enumerate(result.trades)],
            "skipped": [{"ts": s.ts, "reason": s.reason} for s in result.skipped],
            "equity_curve": [{"ts": ts, "equity": money(v)} for ts, v in result.equity],
            "stopped_out": result.stopped_out,
            "data_snapshot": snapshot,
        }

        def trade_rows() -> list[dict[str, Any]]:
            return [
                {
                    "seq": seq,
                    "instrument_id": instrument.id,
                    "side": "BUY" if t.side == LONG else "SELL",
                    "qty": t.units,
                    "entry_ts": t.entry_ts,
                    "entry_price": price(t.entry_price),
                    "exit_ts": t.exit_ts,
                    "exit_price": price(t.exit_price),
                    "exit_reason": t.exit_reason[:64],
                    "gross_pnl": money(t.gross_pnl),
                    "costs": money(t.costs),
                    "pnl": money(t.net_pnl),
                    "mae": money(t.mae),
                    "mfe": money(t.mfe),
                    "costs_json": {"fx": _trade_costs(t), "lots": str(t.lots)},
                }
                for seq, t in enumerate(result.trades, start=1)
            ]

        return Executed(report=report, trade_rows=trade_rows)

    return PreparedRun(
        params=params,
        version=version,
        dsl=dsl,
        instrument=instrument,
        timeframe=timeframe,
        cost_model_json=cost_json,
        premium_source=None,
        data_snapshot=snapshot,
        bar_times=tuple(as_utc(r.ts_utc) for r in in_range),
        execute=execute,
        bar_source=source or instrument.data_source,
    )
