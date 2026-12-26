"""Backtest service (M5, docs/07 Part A). Loads bars, applies the quality gate, runs the replay,
stores the report.

Runs are synchronous in M5 (no worker yet; docs/05 "queued" is deferred). Refused runs store
nothing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.backtest import positions
from app.backtest.costs import IN_EQUITY_INTRADAY_V1, CostModel, equity_cost_model
from app.backtest.metrics import compute_metrics
from app.backtest.multileg import simulate_multileg
from app.backtest.simulator import SimConfig, SimResult, SimulationError, TradeRecord, simulate
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.money import money, price
from app.core.time import as_utc, now_utc
from app.data.broker_history import bar_source
from app.data.provision import ensure_market_data
from app.data.quality import FLAG_GAP, FLAG_OFF_SESSION, FLAG_OUTLIER
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import (
    BacktestMetric,
    BacktestRun,
    BacktestTrade,
    Candle,
    Instrument,
    Strategy,
    StrategyVersion,
    User,
)
from app.fno.catalog import lot_on
from app.fno.costs import FnOCostModel, fno_cost_model
from app.fno.lots import LotSizeError
from app.fno.margin import margin_model_from_config
from app.fno.rates import rate
from app.fno.series import load_continuous, load_specific
from app.fno.underlyings import config_lot_size
from app.live.errors import LiveDataGap
from app.options.premium_breakout import BREAKOUT_NOTE
from app.options.pricer import OptionPricer
from app.strategies.checks_v15 import refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.orderflow import refuse_orderflow
from app.strategies.validator import shorts_rejected

COST_MODELS: dict[str, CostModel] = {IN_EQUITY_INTRADAY_V1.model_id: IN_EQUITY_INTRADAY_V1}
BLOCKING_FLAGS = (FLAG_GAP, FLAG_OUTLIER, FLAG_OFF_SESSION)
COST_COMPONENTS = ("brokerage", "stt", "exchange_txn", "sebi_fee", "stamp_duty", "gst")
METRIC_COLUMNS = (
    "net_return",
    "cagr",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "expectancy",
    "avg_win",
    "avg_loss",
    "payoff_ratio",
    "exposure",
    "turnover",
    "sharpe_like",
)


class BacktestRefused(AppError):
    """The run is refused, not silently adjusted (quality gate, unsupported scope)."""

    code = "BACKTEST_REFUSED"
    http_status = 422


@dataclass(frozen=True)
class BacktestParams:
    strategy_version_id: str
    instrument_id: str
    from_ts: datetime
    to_ts: datetime
    initial_capital: Decimal
    slippage_bps: Decimal
    cost_model_id: str
    contract_mode: str = "specific"
    lots: int | None = None
    fx: dict[str, Any] | None = None  # Forex run options (account currency, leverage, costs)


@dataclass(frozen=True)
class Executed:
    """One replay of a rule document over a prepared window. `trade_rows` gives the
    `BacktestTrade` fields (without `run_id`) and is only called when the run is stored."""

    report: dict[str, Any]
    trade_rows: Callable[[], list[dict[str, Any]]]


@dataclass(frozen=True)
class PreparedRun:
    """The checks and data of one backtest window, loaded once. `execute` replays a rule document
    over it and writes nothing, so a sweep can replay many in-memory variants (D108). A variant
    must keep the timeframe, the option selector and the short rules of the stored version,
    because the data and the scope checks were made for those."""

    params: BacktestParams
    version: StrategyVersion
    dsl: StrategyDSL
    instrument: Instrument
    timeframe: str
    cost_model_json: dict[str, Any]
    # Option runs only: which premiums the run used (MODEL or REAL) and why. Not part of the
    # hashed report, so a model run keeps the hash it had before D108.
    premium_source: dict[str, Any] | None
    data_snapshot: dict[str, Any]
    bar_times: tuple[datetime, ...]  # open time of every bar inside the requested range
    execute: Callable[[StrategyDSL], Executed]
    # Where the bars came from. Stored beside the data snapshot, not in the hashed report.
    bar_source: str = ""


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return as_utc(value).isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def canonical_sha256(report: dict[str, Any]) -> str:
    payload = json.dumps(
        _jsonable(report), sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_owned_version(db: Session, user: User, version_id: str) -> StrategyVersion:
    version = db.get(StrategyVersion, version_id)
    if version is None:
        raise NotFoundError(
            "strategy version not found", details={"strategy_version_id": version_id}
        )
    strategy = db.get(Strategy, version.strategy_id)
    if strategy is None or strategy.user_id != user.id:
        raise NotFoundError(
            "strategy version not found", details={"strategy_version_id": version_id}
        )
    return version


def _quality_gate(rows: list[Candle], from_ts: datetime) -> dict[str, int]:
    """Refuse the range if any in-range bar carries a blocking flag. Returns counts of every flag
    seen."""
    in_range = [r for r in rows if as_utc(r.ts_utc) >= from_ts]
    if not in_range:
        raise BacktestRefused(
            "no candles in the requested range", details={"from_ts": from_ts.isoformat()}
        )
    counts = {flag: 0 for flag in BLOCKING_FLAGS}
    for row in in_range:
        for flag in filter(None, row.quality_flags.split(",")):
            counts[flag] = counts.get(flag, 0) + 1
    blocking = {f: counts[f] for f in BLOCKING_FLAGS if counts.get(f, 0) > 0}
    if blocking:
        raise BacktestRefused(
            "data quality gate refused this range; fix or choose a clean range",
            details={"flags": blocking},
        )
    return counts


def _candles_sha256(rows: list[Candle]) -> str:
    digest = hashlib.sha256()
    for r in rows:
        line = f"{as_utc(r.ts_utc).isoformat()},{r.open},{r.high},{r.low},{r.close},{r.volume}\n"
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def _costs_itemized(trades: list[TradeRecord]) -> dict[str, Decimal]:
    totals = {c: Decimal("0") for c in COST_COMPONENTS}
    for t in trades:
        for c in COST_COMPONENTS:
            totals[c] += getattr(t.buy_costs, c) + getattr(t.sell_costs, c)
    out: dict[str, Decimal] = {c: money(v) for c, v in totals.items()}
    out["total"] = money(sum(out.values(), Decimal("0")))
    return out


def _trade_report(seq: int, t: TradeRecord) -> dict[str, Any]:
    return {
        "seq": seq,
        "qty": t.qty,
        "side": "SELL" if t.side == "SHORT" else "BUY",
        "entry_ts": t.entry_ts,
        "entry_price": price(t.entry_price),
        "exit_ts": t.exit_ts,
        "exit_price": price(t.exit_price),
        "exit_reason": t.exit_reason,
        "gross_pnl": money(t.gross_pnl),
        "costs": money(t.costs),
        "net_pnl": money(t.net_pnl),
        "mae": money(t.mae),
        "mfe": money(t.mfe),
        "margin": money(t.margin),
        "buy_costs": t.buy_costs.to_json(),
        "sell_costs": t.sell_costs.to_json(),
    }


def _build_report(
    params: BacktestParams,
    dsl: StrategyDSL,
    cost_model: CostModel | FnOCostModel,
    config: SimConfig,
    result: SimResult,
    snapshot: dict[str, Any],
    interval_seconds: int,
    real_premiums: bool = False,
) -> dict[str, Any]:
    metrics = compute_metrics(result, params.initial_capital, interval_seconds)
    report = {
        "config": {
            "strategy_version_id": params.strategy_version_id,
            "instrument_id": params.instrument_id,
            "timeframe": dsl.context.timeframe,
            "from_ts": params.from_ts,
            "to_ts": params.to_ts,
            "initial_capital": money(params.initial_capital),
            "slippage_bps": params.slippage_bps,
            "lot_size": config.lot_size,
            # Written one way: a freshly set 0.05 and a loaded 0.050000 are the same tick, and the
            # report is fingerprinted as text.
            "tick_size": price(config.tick_size),
        },
        "cost_model": cost_model.to_json(),
        "costs_itemized": _costs_itemized(result.trades),
        "metrics": metrics,
        "trades": [_trade_report(i + 1, t) for i, t in enumerate(result.trades)],
        "skipped": [{"ts": s.ts, "reason": s.reason} for s in result.skipped],
        "equity_curve": [{"ts": ts, "equity": money(v)} for ts, v in result.equity],
        "data_snapshot": snapshot,
    }
    if positions.numbered(dsl):  # D111: fields are added, never changed (docs/28)
        positions.extend_report(report, dsl, result.trades, real_premiums=real_premiums)
    if dsl.premium_breakout is not None:  # D157: a field is added, none is changed
        report["premium_breakout"] = {
            "rule": dsl.premium_breakout.model_dump(mode="json"),
            "days": [day.to_json() for day in result.breakout_days],
            "note": BREAKOUT_NOTE,
        }
    return report


def _lot_on_or_refuse(db: Session, underlying: str) -> Callable[[date, str], int]:
    """Lot size per trade date. A date before the first lot row is refused, not a server error."""

    def lot_for(day: date, instrument_id: str) -> int:
        try:
            return lot_on(db, underlying, day, instrument_id)
        except LotSizeError as exc:
            raise BacktestRefused(
                f"{exc}; lot size history for {underlying} starts later than this window"
            ) from exc

    return lot_for


def prepare_backtest(db: Session, user: User, params: BacktestParams) -> PreparedRun:
    """Validate the request, load the bars and apply the quality gate. Stores nothing."""
    if params.to_ts <= params.from_ts:
        raise ValidationError("to_ts must be after from_ts")
    if params.initial_capital <= 0:
        raise ValidationError("initial_capital must be positive")
    if params.contract_mode not in ("specific", "continuous"):
        raise ValidationError("contract_mode must be specific or continuous")

    version = _load_owned_version(db, user, params.strategy_version_id)
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_signal_model(dsl, "the Indian backtest")
    refuse_orderflow(dsl, "the Indian backtest")
    timeframe = dsl.context.timeframe

    instrument = db.get(Instrument, params.instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": params.instrument_id})
    from app.fx.pairs import is_fx, refuse_fx_only_rules
    from app.mt5 import MT5_EXCHANGE

    if instrument.exchange == MT5_EXCHANGE:  # a broker symbol's stored bars (D130)
        from app.fx.broker_backtest import prepare_broker_backtest

        return prepare_broker_backtest(db, user, params, version, dsl, instrument)
    if is_fx(instrument):
        from app.fx.backtest_service import prepare_fx_backtest

        return prepare_fx_backtest(db, params, version, dsl, instrument)
    if params.fx is not None:
        raise ValidationError("Forex options were sent for an instrument that is not a pair")
    refuse_fx_only_rules(instrument, dsl.context.market_sessions)
    from app.options.multileg_run import leg_pricers_for, resolve_leg_premiums
    from app.options.real_premiums import REAL, resolve_premiums
    from app.options.run import bars_from_rows, pricer_for, underlying_rows

    leg_pricers: tuple[OptionPricer, ...] | None = None
    try:
        if dsl.options is not None:  # multi-leg (D111): one pricer per leg, no single pricer
            leg_pricers = leg_pricers_for(db, dsl, instrument, params.contract_mode)
            option_pricer = None
        else:
            option_pricer = pricer_for(db, dsl, instrument, params.contract_mode)
    except ValueError as exc:
        raise BacktestRefused(str(exc)) from exc
    if dsl.risk.partial_exits is not None and params.contract_mode == "continuous":
        raise BacktestRefused(
            "partial exits are not supported on the continuous futures series (a rollover would "
            "reopen the position); backtest a specific contract instead"
        )
    cost_model_id = params.cost_model_id
    if option_pricer is not None or leg_pricers is not None:
        traded_segment = "OPT"
        traded_product = "NRML"
        if cost_model_id != "in_fno_v1":
            raise ValidationError(
                "option strategies must use cost model in_fno_v1",
                details={"cost_model": cost_model_id, "required": "in_fno_v1"},
            )
    else:
        traded_segment = "FUT" if params.contract_mode == "continuous" else instrument.segment
        traded_product = "NRML" if traded_segment in ("FUT", "OPT") else "MIS"
    if timeframe == "1d" and (traded_segment, traded_product) != ("FUT", "NRML"):
        raise BacktestRefused(
            "daily timeframe is only supported for futures positional (NRML) strategies; "
            "use an intraday timeframe for equity and options (D71)"
        )
    rejected = shorts_rejected(dsl, traded_segment, traded_product)
    if rejected:
        raise BacktestRefused(rejected)
    if traded_segment in ("FUT", "OPT") and cost_model_id != "in_fno_v1":
        raise BacktestRefused("F&O backtests must use cost model in_fno_v1")
    if cost_model_id == "in_fno_v1" and traded_segment not in ("FUT", "OPT"):
        raise ValidationError("in_fno_v1 is only for FUT and OPT")

    now = now_utc()
    cost_model: CostModel | FnOCostModel | None
    premium_source: dict[str, Any] | None = None
    premium_snapshot: dict[str, Any] = {}
    real_premiums = False
    if leg_pricers is not None:
        cost_model = fno_cost_model("OPT")
        underlying = leg_pricers[0].underlying
        # One premium source for every leg and the whole run, decided before the first bar.
        leg_premiums = resolve_leg_premiums(
            db, instrument, leg_pricers, timeframe, params.from_ts, params.to_ts
        )
        premium_source = leg_premiums.label
        leg_pricers = leg_premiums.pricers
        if leg_premiums.source == REAL:
            real_premiums = True
            rows = leg_premiums.rows
            premium_snapshot = leg_premiums.snapshot
        else:
            if instrument.data_source in ("scrip_master", "flattrade_live"):
                raise BacktestRefused(
                    f"real {underlying} run has no real premiums for every leg; "
                    "it cannot fall back to the synthetic option pricer"
                )
            rows = underlying_rows(db, underlying, timeframe, params.to_ts, now)
        bars = bars_from_rows(rows)
        config = SimConfig(
            initial_capital=params.initial_capital,
            slippage_bps=params.slippage_bps,
            lot_size=config_lot_size(
                db,
                underlying,
                data_source="real" if leg_premiums.source == REAL else "synthetic",
            ),
            tick_size=instrument.tick_size,
            cost_model=cost_model,
            segment="OPT",
            product="NRML",
            underlying=underlying,
            no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
            margin_model=margin_model_from_config(),
            lots_override=params.lots,
        )
    elif option_pricer is not None:
        cost_model = fno_cost_model("OPT")
        # One premium source for the whole run, decided before the first bar (D108, D63).
        premiums = resolve_premiums(
            db, instrument, option_pricer, timeframe, params.from_ts, params.to_ts
        )
        premium_source = premiums.label
        if premiums.source == REAL and premiums.pricer is not None:
            real_premiums = True
            option_pricer = premiums.pricer
            rows = premiums.rows
            premium_snapshot = premiums.snapshot
        else:
            real_instrument = instrument.data_source in (
                "scrip_master",
                "flattrade_live",
            ) or instrument.segment in ("FUT", "OPT")
            if real_instrument:
                raise BacktestRefused(
                    f"real {option_pricer.underlying} run has no real premiums; "
                    "it cannot fall back to the synthetic option pricer"
                )
            rows = underlying_rows(db, option_pricer.underlying, timeframe, params.to_ts, now)
        bars = bars_from_rows(rows)
        underlying = option_pricer.underlying
        config = SimConfig(
            initial_capital=params.initial_capital,
            slippage_bps=params.slippage_bps,
            lot_size=config_lot_size(
                db,
                underlying,
                data_source="real" if premiums.source == REAL else "synthetic",
            ),
            tick_size=instrument.tick_size,
            cost_model=cost_model,
            segment="OPT",
            product="NRML",
            underlying=underlying,
            no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
            margin_model=margin_model_from_config(),
            lots_override=params.lots,
            option_pricer=option_pricer,
        )
    elif traded_segment in ("FUT", "OPT"):
        cost_model = fno_cost_model("OPT" if traded_segment == "OPT" else "FUT")
        try:
            loaded = (
                load_continuous(db, instrument, timeframe, params.to_ts, now)
                if params.contract_mode == "continuous"
                else load_specific(db, instrument, timeframe, params.to_ts, now)
            )
        except ValueError as exc:
            # No real bars, or no futures underlying: a refusal with the reason, not a 500.
            raise BacktestRefused(str(exc)) from exc
        rows = loaded.rows
        bars = loaded.bars
        underlying = loaded.underlying
        lot = (
            config_lot_size(
                db,
                underlying,
                data_source="synthetic"
                if instrument.data_source not in ("scrip_master", "fx_mt5")
                else "real",
                fallback=instrument.lot_size if instrument.segment in ("FUT", "OPT") else None,
            )
            if underlying
            else instrument.lot_size
        )
        config = SimConfig(
            initial_capital=params.initial_capital,
            slippage_bps=params.slippage_bps,
            lot_size=lot,
            tick_size=instrument.tick_size,
            cost_model=cost_model,
            segment=traded_segment,
            product=traded_product,
            daily_bars=timeframe == "1d",
            expiry_date=None if params.contract_mode == "continuous" else instrument.expiry_date,
            underlying=underlying,
            no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
            margin_model=margin_model_from_config(),
            quotes=loaded.quotes,
            lot_on=_lot_on_or_refuse(db, underlying) if underlying else None,
            lots_override=params.lots,
        )
    else:
        cost_model = equity_cost_model(params.cost_model_id)
        if cost_model is None:
            raise ValidationError(
                "unknown cost model",
                details={
                    "cost_model": params.cost_model_id,
                    "known": sorted([*COST_MODELS, "in_fno_v1"]),
                },
            )
        ensure_market_data(db, instrument, now)
        rows = list(
            db.scalars(
                select(Candle)
                .where(
                    Candle.instrument_id == instrument.id,
                    Candle.timeframe == timeframe,
                    Candle.ts_utc <= as_utc(params.to_ts),
                )
                .order_by(Candle.ts_utc.asc())
            ).all()
        )
        bars = [
            Bar(
                ts=as_utc(r.ts_utc),
                open=r.open,
                high=r.high,
                low=r.low,
                close=r.close,
                volume=r.volume,
            )
            for r in rows
        ]
        config = SimConfig(
            initial_capital=params.initial_capital,
            slippage_bps=params.slippage_bps,
            lot_size=instrument.lot_size,
            tick_size=instrument.tick_size,
            cost_model=cost_model,
        )
    flag_counts = _quality_gate(rows, as_utc(params.from_ts))
    in_range = [r for r in rows if as_utc(r.ts_utc) >= as_utc(params.from_ts)]
    snapshot = {
        "candles_sha256": _candles_sha256(rows),
        "bars_loaded": len(rows),
        "warmup_bars": len(rows) - len(in_range),
        "bars_in_range": len(in_range),
        "first_ts": as_utc(in_range[0].ts_utc),
        "last_ts": as_utc(in_range[-1].ts_utc),
        "quality_gate": "PASSED",
        "quality_flag_counts": flag_counts,
        **premium_snapshot,
    }

    def execute(variant: StrategyDSL) -> Executed:
        try:
            if leg_pricers is not None:
                result = simulate_multileg(
                    variant, bars, config, leg_pricers, start_ts=as_utc(params.from_ts)
                )
            else:
                result = simulate(variant, bars, config, start_ts=as_utc(params.from_ts))
        except SimulationError as exc:
            raise BacktestRefused(str(exc)) from exc
        except LiveDataGap as exc:
            # Real-premium runs only: the model is never used to fill a hole (D108).
            raise BacktestRefused(
                f"{exc} while a position was held; a real-premium run never falls back to the "
                "model. Choose a range the stored premiums cover."
            ) from exc
        report = _build_report(
            params,
            variant,
            cost_model,
            config,
            result,
            snapshot,
            INTERVAL_SECONDS[timeframe],
            real_premiums,
        )

        def trade_rows() -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for seq, t in enumerate(result.trades, start=1):
                known = db.get(Instrument, t.instrument_id) if t.instrument_id else None
                out.append(
                    {
                        "seq": seq,
                        "instrument_id": (
                            t.instrument_id if t.instrument_id and known else instrument.id
                        ),
                        "side": "SELL" if t.side == "SHORT" else "BUY",
                        "qty": t.qty,
                        "entry_ts": t.entry_ts,
                        "entry_price": price(t.entry_price),
                        "exit_ts": t.exit_ts,
                        "exit_price": price(t.exit_price),
                        "exit_reason": t.exit_reason,
                        "gross_pnl": money(t.gross_pnl),
                        "costs": money(t.costs),
                        "pnl": money(t.net_pnl),
                        "mae": money(t.mae),
                        "mfe": money(t.mfe),
                        "costs_json": _jsonable(
                            {
                                "buy": t.buy_costs.to_json(),
                                "sell": t.sell_costs.to_json(),
                                "margin": str(money(t.margin)),
                                **positions.trade_extra(t),
                            }
                        ),
                    }
                )
            return out

        return Executed(report=report, trade_rows=trade_rows)

    return PreparedRun(
        params=params,
        version=version,
        dsl=dsl,
        instrument=instrument,
        timeframe=timeframe,
        cost_model_json=cost_model.to_json(),
        premium_source=premium_source,
        data_snapshot=snapshot,
        bar_times=tuple(as_utc(r.ts_utc) for r in in_range),
        execute=execute,
        # Modelled option runs build the underlying bars in memory, with no load record to read.
        bar_source="synthetic"
        if any(not r.instrument_id for r in rows)
        else bar_source(db, {r.instrument_id for r in rows}, timeframe, instrument.data_source),
    )


def store_run(db: Session, user: User, prepared: PreparedRun, executed: Executed) -> BacktestRun:
    """Store one successful run with its metrics and trades."""
    params, report = prepared.params, executed.report
    run = BacktestRun(
        user_id=user.id,
        strategy_version_id=prepared.version.id,
        instrument_id=prepared.instrument.id,
        timeframe=prepared.timeframe,
        from_ts=as_utc(params.from_ts),
        to_ts=as_utc(params.to_ts),
        status="SUCCEEDED",
        cost_model_json=prepared.cost_model_json,
        config_json=_jsonable(report["config"]),
        data_snapshot_json=_jsonable(
            {**report["data_snapshot"], "bar_source": prepared.bar_source}
        ),
        report_json=_jsonable(report),
        result_sha256=canonical_sha256(report),
        premium_source_json=prepared.premium_source,
        finished_at=now_utc(),
    )
    db.add(run)
    db.flush()

    metrics = report["metrics"]
    db.add(
        BacktestMetric(
            run_id=run.id,
            **{col: metrics[col] for col in METRIC_COLUMNS},
            metrics_json=_jsonable(metrics),
        )
    )
    for row in executed.trade_rows():
        db.add(BacktestTrade(run_id=run.id, **row))
    db.commit()
    db.refresh(run)
    return run


def run_backtest(db: Session, user: User, params: BacktestParams) -> BacktestRun:
    prepared = prepare_backtest(db, user, params)
    return store_run(db, user, prepared, prepared.execute(prepared.dsl))
