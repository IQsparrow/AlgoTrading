"""One live step for a paper-live deployment (D80-D84). Reuses the paper engine and the shared
persistence in paper/service.py. Inputs are live data only: real contracts, the live index, and
real option premiums and quotes. Nothing synthetic is read.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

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
from app.fno.rates import configured_lot_size, rate
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.fno.underlyings import resolve_underlying
from app.live.bars import MINUTE, is_session_minute
from app.live.fills import FillQuote, option_fill_price
from app.live.master import live_index_instrument, require_listed
from app.live.premium import LiveOptionPricer, PremiumBar
from app.live.quotes import QuoteRules
from app.options.run import bars_from_rows
from app.options.selection import OptionContract, Selection
from app.paper.engine import EngineState, advance
from app.paper.risk import RULE_DATA_GAP, RULE_ENTRY_CUTOFF, RULE_FEED_HALT, RiskLimits
from app.paper.service import (
    _persist_run,
    _profile,
    account_day_loss_halt,
    ledger_balance,
)
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar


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
    )
    cash = ledger_balance(db, account.id)
    from_ts = as_utc(dep.from_ts)
    state = EngineState.from_json(dep.engine_state_json)
    config, bars, rows_count = _build_inputs(db, dep, dsl, instrument, now, cash, rules)
    _record_gaps(db, dep, account, state, bars)
    try:
        result = advance(dsl, bars, state, config, limits, cash, from_ts)
    except LotSizeError as exc:
        db.rollback()
        raise ValidationError(str(exc), details={"rule": "LOT_SIZE"}) from exc
    except SimulationError as exc:
        db.rollback()
        raise ValidationError(str(exc)) from exc
    return _persist_run(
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


def _record_gaps(
    db: Session, dep: PaperDeployment, account: Account, state: EngineState, bars: list[Bar]
) -> None:
    """A DATA_GAP risk event for each live gap after the saved cursor (D89). The engine skips the
    gap and continues from the next bar; each gap is recorded once, with its length in minutes."""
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
        if state.cursor_ts is not None and ts <= state.cursor_ts:
            continue
        if previous is not None and ts - previous > span:
            missing = _missing_session_minutes(previous + span, ts)
            if missing and ts not in recorded:
                recorded.add(ts)
                db.add(
                    RiskEvent(
                        account_id=account.id,
                        deployment_id=dep.id,
                        order_id=None,
                        rule=RULE_DATA_GAP,
                        decision="INFO",
                        reason=(
                            f"live data gap: {missing} session minute(s) missing before "
                            f"{to_ist(ts):%H:%M} IST; processing continues after it (D89)"
                        ),
                        ts_utc=ts,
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
    config = SimConfig(
        initial_capital=cash,
        slippage_bps=dep.slippage_bps,
        lot_size=configured_lot_size(underlying) if underlying else instrument.lot_size,
        tick_size=instrument.tick_size,
        cost_model=fno_cost_model("FUT"),
        segment="FUT",
        product="NRML",
        expiry_date=instrument.expiry_date,
        underlying=underlying,
        no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
        margin_model=margin_model_from_config(),
        lot_on=(
            lambda day, iid, name=underlying, own=instrument.id: lot_on(db, name, day, iid or own)
        )
        if underlying
        else None,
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
        underlying = resolve_underlying(instrument.underlying_symbol or instrument.symbol)
        if underlying is None:
            raise ValidationError("option strategy has no known underlying")
        index = instrument
        pinned = None
    else:
        underlying = resolve_underlying(instrument.underlying_symbol or "")
        if underlying is None:
            raise ValidationError("option contract has no known underlying")
        if instrument.strike is None or instrument.option_type not in ("CE", "PE"):
            raise ValidationError("option contract is missing its strike or right")
        if instrument.expiry_date is None:
            raise ValidationError("option contract is missing its expiry")
        index = live_index_instrument(db, underlying)
        pinned = OptionContract(
            underlying=underlying,
            right=instrument.option_type,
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
        lot_size=configured_lot_size(underlying),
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
    )
    return config, bars_from_rows(rows), len(rows)
