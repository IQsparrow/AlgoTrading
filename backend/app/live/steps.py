"""One live step for a paper-live deployment (D80-D84). Reuses the paper engine and the shared
persistence in paper/service.py. Inputs are live data only: real contracts, the live index, and
real option premiums and quotes. Nothing synthetic is read.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.alerts.events import daily_loss, force_exit
from app.alerts.service import notify
from app.backtest.simulator import SimConfig, SimulationError
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc, now_utc, to_ist
from app.data.aggregate import interval
from app.db.models import (
    Account,
    Candle,
    Instrument,
    LiveQuoteSnapshot,
    PaperDeployment,
    Position,
    RiskEvent,
    StrategyVersion,
)
from app.fno.catalog import lot_on
from app.fno.costs import fno_cost_model
from app.fno.lots import LotSizeError
from app.fno.margin import margin_model_from_config
from app.fno.rates import rate
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.fno.underlyings import config_lot_size, resolve_underlying
from app.live.bars import MINUTE, is_session_minute
from app.live.fills import FillQuote, option_fill_price
from app.live.master import live_index_instrument, require_listed
from app.live.premium import LiveOptionPricer, PremiumBar
from app.live.quotes import QuoteRules
from app.options.pricing import Right
from app.options.run import bars_from_rows
from app.options.selection import OptionContract, Selection
from app.paper.engine import EngineState, Notice, advance
from app.paper.risk import (
    RULE_DATA_GAP,
    RULE_ENTRY_CUTOFF,
    RULE_FEED_HALT,
    RULE_FORCE_EXIT,
    RiskLimits,
)
from app.paper.service import (
    _persist_run,
    _profile,
    account_day_loss_halt,
    ledger_balance,
)
from app.signals import service as signal_service
from app.strategies.checks_v15 import refuse_backtest_only, refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.orderflow import refuse_orderflow


@dataclass(frozen=True)
class LiveHalt:
    rule: str
    reason: str


def live_halt(*, token_ok: bool, feed_stale: bool, after_cutoff: bool) -> LiveHalt | None:
    """The first live reason that blocks new entries, or None when entries may proceed."""
    if not token_ok:
        return LiveHalt(RULE_FEED_HALT, "Flattrade session missing or expired: reconnect")
    if feed_stale:
        return LiveHalt(RULE_FEED_HALT, "feed stale: no message within the limit")
    if after_cutoff:
        return LiveHalt(RULE_ENTRY_CUTOFF, "entry cut-off reached; no new entries today")
    return None


def validate_live_deployment(
    *,
    instrument: Instrument,
    dsl: StrategyDSL,
    contract_mode: str,
    today: date | None = None,
) -> None:
    """Refuse a paper-live deployment that is not on live data (docs/20 section 4)."""
    today = today or to_ist(now_utc()).date()
    refuse_backtest_only(dsl, "live paper trading")
    refuse_signal_model(dsl, "live paper trading")
    refuse_orderflow(dsl, "live paper trading")
    if contract_mode != "specific":
        raise ValidationError("live deployments trade a specific contract; continuous is not built")
    if dsl.option is not None:
        if instrument.segment != "IDX" or instrument.data_source != REAL_LIVE_SOURCE:
            raise ValidationError(
                "an option strategy on live data runs on the live index (e.g. NIFTY-LIVE)"
            )
        return
    if instrument.segment in ("FUT", "OPT"):
        require_listed(instrument, today)
        return
    raise ValidationError("paper-live supports listed futures and options, or the live index")


def _candles(db: Session, instrument_id: str, timeframe: str, now: datetime) -> list[Candle]:
    return list(
        db.scalars(
            select(Candle)
            .where(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == timeframe,
                Candle.ts_utc <= as_utc(now),
            )
            .order_by(Candle.ts_utc.asc())
        ).all()
    )


def _premium_map(
    db: Session, contracts: dict[str, str], timeframe: str, since: datetime
) -> dict[tuple[str, datetime], PremiumBar]:
    if not contracts:
        return {}
    symbol_of = {instrument_id: symbol for symbol, instrument_id in contracts.items()}
    rows = db.scalars(
        select(Candle).where(
            Candle.instrument_id.in_(list(contracts.values())),
            Candle.timeframe == timeframe,
            Candle.ts_utc >= as_utc(since),
        )
    ).all()
    return {
        (symbol_of[row.instrument_id], as_utc(row.ts_utc)): (row.open, row.high, row.low, row.close)
        for row in rows
    }


def _quote_map(
    db: Session, instrument_ids: list[str], since: datetime
) -> dict[tuple[str, datetime], FillQuote]:
    if not instrument_ids:
        return {}
    rows = db.scalars(
        select(LiveQuoteSnapshot).where(
            LiveQuoteSnapshot.instrument_id.in_(instrument_ids),
            LiveQuoteSnapshot.ts_utc >= as_utc(since),
        )
    ).all()
    return {
        (row.instrument_id, as_utc(row.ts_utc)): FillQuote(
            bid=row.bid,
            ask=row.ask,
            quote_at=None if row.quote_at_utc is None else as_utc(row.quote_at_utc),
        )
        for row in rows
    }


def _listed_options(db: Session, underlying: str, today: date) -> list[Instrument]:
    return list(
        db.scalars(
            select(Instrument).where(
                Instrument.segment == "OPT",
                Instrument.underlying_symbol == underlying,
                Instrument.data_source == SCRIP_MASTER_SOURCE,
                Instrument.active.is_(True),
                Instrument.expiry_date >= today,
            )
        ).all()
    )


def _fill_gate(
    quotes: dict[tuple[str, datetime], FillQuote],
    ids_by_symbol: dict[str, str],
    tick_by_symbol: dict[str, Decimal],
    rules: QuoteRules,
) -> Callable[[datetime, str, OptionContract], tuple[Decimal | None, str | None]]:
    def gate(
        fill_ts: datetime, side: str, leg: OptionContract
    ) -> tuple[Decimal | None, str | None]:
        instrument_id = ids_by_symbol.get(leg.symbol)
        snapshot = None
        if instrument_id is not None:
            snapshot = quotes.get((instrument_id, as_utc(fill_ts) - MINUTE))
        tick = tick_by_symbol.get(leg.symbol, Decimal("0.05"))
        return option_fill_price(snapshot, side, fill_ts, rules, tick)

    return gate


def _other_open(db: Session, account_id: str, instrument_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(Position)
            .where(
                Position.account_id == account_id,
                Position.instrument_id != instrument_id,
                Position.net_qty != 0,
            )
        )
        or 0
    )


def subscription_start(
    db: Session, dep: PaperDeployment, instrument: Instrument, now: datetime
) -> datetime:
    """When the deployment's live data begins: max(from_ts, its first stored bar) (D89).

    An option deployment's history before its subscription is not a gap; it was never watched. With
    no stored bar yet, the start is `now`, so nothing before this step is decided or reported.
    """
    from_ts = as_utc(dep.from_ts)
    if instrument.segment == "OPT":
        ids = [instrument.id]
    elif _is_option_strategy(db, dep):
        underlying = resolve_underlying(db, instrument.underlying_symbol or instrument.symbol)
        listed = _listed_options(db, underlying, to_ist(now).date()) if underlying else []
        ids = [row.id for row in listed]
    else:
        return from_ts
    first = db.scalar(
        select(func.min(Candle.ts_utc)).where(
            Candle.instrument_id.in_(ids), Candle.timeframe == dep.timeframe
        )
    )
    return max(from_ts, as_utc(first) if first is not None else as_utc(now))


def _is_option_strategy(db: Session, dep: PaperDeployment) -> bool:
    version = db.get(StrategyVersion, dep.strategy_version_id)
    return version is not None and StrategyDSL.model_validate(version.dsl_json).option is not None


def step_live(
    db: Session,
    dep: PaperDeployment,
    *,
    now: datetime,
    halt: LiveHalt | None,
    global_kill: bool,
    rules: QuoteRules,
) -> dict[str, Any]:
    """Process the closed live bars after the saved cursor, then persist the run."""
    now = as_utc(now)
    account = db.get(Account, dep.account_id)
    version = db.get(StrategyVersion, dep.strategy_version_id)
    instrument = db.get(Instrument, dep.instrument_id)
    if account is None or version is None or instrument is None:
        raise NotFoundError("live deployment is incomplete", details={"deployment_id": dep.id})
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_backtest_only(dsl, "live paper trading")
    refuse_signal_model(dsl, "live paper trading")
    refuse_orderflow(dsl, "live paper trading")
    profile = _profile(db, account.id)
    day_loss = account_day_loss_halt(db, account, profile, now)
    chosen = halt or (LiveHalt(*day_loss) if day_loss else None)
    limits = RiskLimits(
        kill_switch=profile.kill_switch or global_kill,
        max_order_qty=profile.max_order_qty,
        max_notional=None,  # F&O: margin and cash bound exposure (D66)
        max_open_positions=profile.max_open_positions,
        other_open_positions=_other_open(db, account.id, instrument.id),
        entries_halt_rule=chosen.rule if chosen else None,
        entries_halt_reason=chosen.reason if chosen else "",
        max_trade_loss=profile.max_trade_loss if profile.max_trade_loss > 0 else None,
    )
    cash = ledger_balance(db, account.id)
    from_ts = subscription_start(db, dep, instrument, now)
    state = EngineState.from_json(dep.engine_state_json)
    config, bars, rows_count = _build_inputs(db, dep, dsl, instrument, now, cash, rules)
    _record_gaps(db, dep, account, state, bars, from_ts)
    queued = signal_service.queue_for(db, dep, dsl, bars)
    cursor_before = state.cursor_ts
    try:
        result = advance(
            dsl,
            bars,
            state,
            config,
            limits,
            cash,
            from_ts,
            signals=queued[0] if queued else None,
        )
    except LotSizeError as exc:
        db.rollback()
        raise ValidationError(str(exc), details={"rule": "LOT_SIZE"}) from exc
    except SimulationError as exc:
        db.rollback()
        raise ValidationError(str(exc)) from exc
    if queued:
        signal_service.settle(
            queued[0], queued[1], bars, cursor_before=cursor_before, cursor_after=state.cursor_ts
        )
    summary = _persist_run(
        db,
        dep,
        account,
        instrument,
        state,
        result,
        cash,
        rows=rows_count,
        bars=len(bars),
        data_halted_at=None,
    )
    for event in result.events:
        if isinstance(event, Notice) and event.rule == RULE_FORCE_EXIT:
            notify(force_exit(dep.id, instrument.symbol, event.reason))
    if day_loss:
        notify(daily_loss(account.name, account.id, to_ist(now).date()))
    return summary


def _record_gaps(
    db: Session,
    dep: PaperDeployment,
    account: Account,
    state: EngineState,
    bars: list[Bar],
    from_ts: datetime,
) -> None:
    """One DATA_GAP risk event per contiguous gap in the live bars after the saved cursor (D89).

    The event is stamped at the gap's start and states its start, end, and session minutes. The
    engine skips the gap and continues from the next bar. Bars before `from_ts` are not gaps.
    """
    span = interval(dep.timeframe)
    recorded = {
        as_utc(ts)
        for ts in db.scalars(
            select(RiskEvent.ts_utc).where(
                RiskEvent.deployment_id == dep.id, RiskEvent.rule == RULE_DATA_GAP
            )
        )
    }
    previous = state.cursor_ts
    for bar in bars:
        ts = as_utc(bar.ts)
        if ts < from_ts or (state.cursor_ts is not None and ts <= state.cursor_ts):
            continue
        if previous is not None and ts - previous > span:
            start = previous + span
            missing = _missing_session_minutes(start, ts)
            if missing and start not in recorded:
                recorded.add(start)
                db.add(
                    RiskEvent(
                        account_id=account.id,
                        deployment_id=dep.id,
                        order_id=None,
                        rule=RULE_DATA_GAP,
                        decision="INFO",
                        reason=(
                            f"live data gap: {missing} session minute(s) missing, "
                            f"{to_ist(start):%H:%M}-{to_ist(ts):%H:%M} IST; "
                            "processing continues after it (D89)"
                        ),
                        ts_utc=start,
                    )
                )
        previous = ts


def _missing_session_minutes(start: datetime, end: datetime) -> int:
    """Session minutes in [start, end): the length of a gap, counting only trading time."""
    count = 0
    minute = start
    while minute < end:
        if is_session_minute(minute):
            count += 1
        minute += MINUTE
    return count


def _force_exit_after() -> timedelta | None:
    """How long a held option may lack a usable quote before a forced exit (D89), or None."""
    settings = get_settings()
    if not settings.live_gap_force_exit_on:
        return None
    return timedelta(minutes=settings.live_gap_force_exit_min)


def _build_inputs(
    db: Session,
    dep: PaperDeployment,
    dsl: StrategyDSL,
    instrument: Instrument,
    now: datetime,
    cash: Decimal,
    rules: QuoteRules,
) -> tuple[SimConfig, list[Bar], int]:
    """Bars and the engine config for the traded instrument, from live data only."""
    if dsl.option is not None or instrument.segment == "OPT":
        return _option_inputs(db, dep, dsl, instrument, now, cash, rules)
    if instrument.segment != "FUT":
        raise ValidationError("paper-live supports futures and options")
    rows = _candles(db, instrument.id, dep.timeframe, now)
    underlying = instrument.underlying_symbol or ""
    lot_for_underlying: Callable[[date, str], int] | None = None
    if underlying:

        def lot_for_underlying(
            day: date, iid: str, name: str = underlying, own: str = instrument.id
        ) -> int:
            return lot_on(db, name, day, iid or own)

    config = SimConfig(
        initial_capital=cash,
        slippage_bps=dep.slippage_bps,
        lot_size=(
            config_lot_size(
                db,
                underlying,
                data_source="synthetic"
                if instrument.data_source not in ("scrip_master", "fx_mt5")
                else "real",
                fallback=instrument.lot_size,
            )
            if underlying
            else instrument.lot_size
        ),
        tick_size=instrument.tick_size,
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        expiry_date=instrument.expiry_date,
        underlying=underlying,
        no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
        margin_model=margin_model_from_config(),
        lot_on=lot_for_underlying,
        lots_override=dep.lots_override,
    )
    return config, bars_from_rows(rows), len(rows)


def _option_lot_on(
    db: Session, underlying: str, contracts: dict[str, str]
) -> Callable[[date, str], int]:
    """Lot size of a live option contract on a day. The engine passes the leg's symbol; the lot
    row is keyed by the contract's instrument id, so the symbol is mapped to its id first (D55)."""

    def lot_on_contract(day: date, key: str) -> int:
        return lot_on(db, underlying, day, contracts.get(key, key))

    return lot_on_contract


def _option_inputs(
    db: Session,
    dep: PaperDeployment,
    dsl: StrategyDSL,
    instrument: Instrument,
    now: datetime,
    cash: Decimal,
    rules: QuoteRules,
) -> tuple[SimConfig, list[Bar], int]:
    """Index bars from the live index, real premiums, and quote-gated option fills (D82, D83)."""
    if dsl.option is not None:
        underlying = resolve_underlying(db, instrument.underlying_symbol or instrument.symbol)
        if underlying is None:
            raise ValidationError("option strategy has no known underlying")
        index = instrument
        pinned = None
    else:
        underlying = resolve_underlying(db, instrument.underlying_symbol or "")
        if underlying is None:
            raise ValidationError("option contract has no known underlying")
        if instrument.strike is None or instrument.option_type not in ("CE", "PE"):
            raise ValidationError("option contract is missing its strike or right")
        if instrument.expiry_date is None:
            raise ValidationError("option contract is missing its expiry")
        index = live_index_instrument(db, underlying)
        pinned = OptionContract(
            underlying=underlying,
            right=cast(Right, instrument.option_type),  # checked to be CE or PE above
            strike=instrument.strike,
            expiry=instrument.expiry_date,
            symbol=instrument.symbol,
        )
    today = to_ist(now).date()
    listed = _listed_options(db, underlying, today)
    contracts = {row.symbol: row.id for row in listed}
    tick_by_symbol = {row.symbol: row.tick_size for row in listed}
    since = as_utc(dep.from_ts)
    premiums = _premium_map(db, contracts, dep.timeframe, since)
    quotes = _quote_map(db, list(contracts.values()), since - MINUTE)
    selection = (
        Selection(dsl.option.right, dsl.option.moneyness, dsl.option.expiry)
        if dsl.option is not None
        else None
    )
    pricer = LiveOptionPricer(underlying, premiums=premiums, selector=selection, pinned=pinned)
    rows = _candles(db, index.id, dep.timeframe, now)
    config = SimConfig(
        initial_capital=cash,
        slippage_bps=dep.slippage_bps,
        lot_size=config_lot_size(
            db,
            underlying,
            data_source="synthetic"
            if instrument.data_source not in ("scrip_master", "fx_mt5")
            else "real",
        ),
        tick_size=index.tick_size,
        cost_model=fno_cost_model("OPT"),
        segment="OPT",
        product="NRML",
        underlying=underlying,
        no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
        margin_model=margin_model_from_config(),
        lot_on=_option_lot_on(db, underlying, contracts),
        lots_override=dep.lots_override,
        option_pricer=pricer,
        live_fill=_fill_gate(quotes, contracts, tick_by_symbol, rules),
        bar_span=interval(dep.timeframe),
        force_exit_after=_force_exit_after(),
        session_minutes=_missing_session_minutes,
    )
    return config, bars_from_rows(rows), len(rows)
