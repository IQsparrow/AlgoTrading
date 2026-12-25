"""Paper trading service (M6, docs/07 Part B). Owns database writes; the engine and risk checks are
pure.

Each deployment step replays the bars after the saved cursor through `advance`, then writes every
event in one transaction: orders with their lifecycle events, executions, positions, cash ledger
rows, and risk events. The engine state is saved in the same transaction, so a restart resumes
exactly where the last step committed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.alerts.events import kill_switch
from app.alerts.service import notify
from app.backtest.costs import equity_cost_model
from app.backtest.service import BLOCKING_FLAGS
from app.backtest.simulator import SimConfig, SimulationError
from app.core.errors import (
    DuplicateDeployment,
    DuplicateOrder,
    NotFoundError,
    ValidationError,
)
from app.core.money import money
from app.core.time import as_utc, now_utc, to_ist
from app.core.valuation import OpenValue, account_equity
from app.data.provision import ensure_market_data
from app.db.models import (
    Account,
    Candle,
    CashLedger,
    Execution,
    Instrument,
    Order,
    OrderEvent,
    PaperDeployment,
    Position,
    RiskEvent,
    RiskProfile,
    Strategy,
    StrategyVersion,
    User,
)
from app.fno.lots import LotSizeError
from app.live.controls import entries_killed
from app.paper.engine import AdvanceResult, Block, EngineState, Fill, Notice, advance
from app.paper.reconcile import ExecRow, LedgerRow, PositionRow, reconcile
from app.paper.risk import (
    RULE_DATA_QUALITY,
    RULE_KILL_SWITCH,
    RULE_LOT_SIZE,
    RULE_MAX_DAILY_LOSS,
    RiskLimits,
)
from app.paper.trades import Fill as TradeFill
from app.paper.trades import pair_fills
from app.strategies.checks_v15 import refuse_backtest_only, refuse_signal_model
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar
from app.strategies.orderflow import refuse_orderflow
from app.strategies.validator import shorts_rejected

if TYPE_CHECKING:
    from app.backtest.costs import CostModel
    from app.fno.costs import FnOCostModel


PAPER_MODE = "paper"
LIVE_MODE = "paper-live"  # stepped by the live feed runner only (docs/20, D80)
ZERO = Decimal("0")
COST_MODEL_ID = "in_equity_intraday_v1"


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


def _owned_version(db: Session, user: User, version_id: str) -> StrategyVersion:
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


def _owned_account(db: Session, user: User, account_id: str) -> Account:
    account = db.get(Account, account_id)
    if account is None or account.user_id != user.id or account.mode != PAPER_MODE:
        raise NotFoundError("paper account not found", details={"account_id": account_id})
    return account


def _owned_deployment(
    db: Session, user: User, deployment_id: str
) -> tuple[PaperDeployment, Account]:
    dep = db.get(PaperDeployment, deployment_id)
    if dep is None:
        raise NotFoundError("paper deployment not found", details={"deployment_id": deployment_id})
    return dep, _owned_account(db, user, dep.account_id)


def _owned_order(db: Session, user: User, order_id: str) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise NotFoundError("order not found", details={"order_id": order_id})
    _owned_account(db, user, order.account_id)
    return order


def _profile(db: Session, account_id: str) -> RiskProfile:
    profile = db.scalar(select(RiskProfile).where(RiskProfile.account_id == account_id))
    if profile is None:
        raise NotFoundError("risk profile not found", details={"account_id": account_id})
    return profile


# ---------------------------------------------------------------------------
# Accounts, ledger, and risk controls
# ---------------------------------------------------------------------------


def ledger_balance(db: Session, account_id: str) -> Decimal:
    last = db.scalar(
        select(CashLedger)
        .where(CashLedger.account_id == account_id)
        .order_by(CashLedger.seq.desc())
        .limit(1)
    )
    return last.balance_after if last is not None else ZERO


def list_accounts(db: Session, user: User) -> list[Account]:
    return list(
        db.scalars(
            select(Account)
            .where(Account.user_id == user.id, Account.mode == PAPER_MODE)
            .order_by(Account.created_at)
        ).all()
    )


def create_account(db: Session, user: User, *, name: str, capital: Decimal) -> Account:
    if capital <= 0:
        raise ValidationError("capital must be positive")
    capital = money(capital)
    account = Account(
        user_id=user.id,
        name=name,
        market="IN",
        mode=PAPER_MODE,
        base_currency="INR",
        capital_allocation=capital,
        enabled=True,
    )
    db.add(account)
    db.flush()
    db.add(RiskProfile(account_id=account.id))
    db.add(
        CashLedger(
            account_id=account.id,
            entry_type="ADJUST",
            amount=capital,
            balance_after=capital,
            ref_order_id=None,
            ts_utc=now_utc(),
        )
    )
    db.commit()
    db.refresh(account)
    return account


def _mark(db: Session, position: Position) -> Decimal:
    """Value an open position at the last close on the deployment timeframe, or at cost if none
    exists."""
    dep = db.scalar(
        select(PaperDeployment).where(
            PaperDeployment.account_id == position.account_id,
            PaperDeployment.instrument_id == position.instrument_id,
        )
    )
    if dep is None:
        return position.avg_price
    last = db.scalar(
        select(Candle)
        .where(Candle.instrument_id == position.instrument_id, Candle.timeframe == dep.timeframe)
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )
    return last.close if last is not None else position.avg_price


def _blocked_margin(db: Session, account_id: str, instrument_id: str) -> Decimal:
    """Margin blocked by the opening fill of an open position. Scaling in is not supported, so the
    latest fill of an open position is that opening fill."""
    last = db.scalar(
        select(Execution)
        .where(Execution.account_id == account_id, Execution.instrument_id == instrument_id)
        .order_by(Execution.seq.desc())
        .limit(1)
    )
    if last is None or last.cash_model != "margin":
        return ZERO
    return last.margin


def instrument_display(row: Instrument) -> dict[str, Any]:
    """What a table needs to name a contract: symbol, expiry, strike and CE or PE."""
    return {
        "symbol": row.symbol,
        "segment": row.segment,
        "expiry": None if row.expiry_date is None else row.expiry_date.isoformat(),
        "strike": None if row.strike is None else format(row.strike.normalize(), "f"),
        "option_type": row.option_type,
    }


def account_view(db: Session, user: User, account_id: str) -> dict[str, Any]:
    account = _owned_account(db, user, account_id)
    profile = _profile(db, account.id)
    cash = ledger_balance(db, account.id)
    positions = list(
        db.scalars(
            select(Position)
            .where(Position.account_id == account.id)
            .order_by(Position.instrument_id)
        ).all()
    )
    realized_total = sum((p.realized_pnl for p in positions), ZERO)
    names = {
        row.id: row
        for row in db.scalars(
            select(Instrument).where(Instrument.id.in_({p.instrument_id for p in positions}))
        )
    }
    valued: list[OpenValue] = []
    open_rows: list[dict[str, Any]] = []
    for p in positions:
        if p.net_qty == 0:
            continue
        mark = _mark(db, p)
        margin = _blocked_margin(db, account.id, p.instrument_id)
        valued.append(OpenValue(p.net_qty, p.avg_price, mark, margin))
        named = names.get(p.instrument_id)
        open_rows.append(
            {
                "instrument_id": p.instrument_id,
                "instrument": None if named is None else instrument_display(named),
                "net_qty": p.net_qty,
                "avg_price": str(p.avg_price),
                "mark_price": str(mark),
                "market_value": str(money(p.net_qty * mark)),
                "blocked_margin": str(money(margin)),
                "unrealized_pnl": str(money((mark - p.avg_price) * p.net_qty)),
                "realized_pnl": str(money(p.realized_pnl)),
            }
        )
    equity = account_equity(cash, valued)
    return {
        "id": account.id,
        "name": account.name,
        "mode": account.mode,
        "base_currency": account.base_currency,
        "capital": str(money(account.capital_allocation)),
        "cash": str(money(cash)),
        "equity": str(money(equity)),
        "realized_pnl": str(money(realized_total)),
        "kill_switch": profile.kill_switch,
        "risk_profile": {
            "max_order_qty": profile.max_order_qty,
            "max_notional": str(profile.max_notional),
            "max_open_positions": profile.max_open_positions,
            "max_daily_loss": str(profile.max_daily_loss),
            "max_trade_loss": str(profile.max_trade_loss),
            "version": profile.version,
        },
        "positions": open_rows,
        "created_at": as_utc(account.created_at).isoformat(),
    }


RULE_RISK_PROFILE = "RISK_PROFILE"


def update_risk_profile(
    db: Session,
    user: User,
    account_id: str,
    *,
    expected_version: int,
    max_order_qty: int,
    max_notional: Decimal,
    max_open_positions: int,
    max_trade_loss: Decimal | None = None,
    max_daily_loss: Decimal | None = None,
) -> RiskProfile:
    """Edit the limits enforced on paper entries. Each change is an INFO risk event. The two loss
    limits are optional here: left out, they keep their value. `max_trade_loss` 0 means no
    per-trade limit (D100)."""
    account = _owned_account(db, user, account_id)
    profile = _profile(db, account.id)
    if profile.version != expected_version:
        raise ValidationError(
            "risk profile changed since it was loaded; reload and try again",
            details={"version": profile.version},
        )
    new_notional = money(max_notional)
    new_trade_loss = profile.max_trade_loss if max_trade_loss is None else money(max_trade_loss)
    new_daily_loss = profile.max_daily_loss if max_daily_loss is None else money(max_daily_loss)
    changes = [
        f"{name} {old} -> {new}"
        for name, old, new in (
            ("max_order_qty", profile.max_order_qty, max_order_qty),
            ("max_notional", profile.max_notional, new_notional),
            ("max_open_positions", profile.max_open_positions, max_open_positions),
            ("max_trade_loss", profile.max_trade_loss, new_trade_loss),
            ("max_daily_loss", profile.max_daily_loss, new_daily_loss),
        )
        if old != new
    ]
    if changes:
        before = profile.version
        profile.max_order_qty = max_order_qty
        profile.max_notional = new_notional
        profile.max_open_positions = max_open_positions
        profile.max_trade_loss = new_trade_loss
        profile.max_daily_loss = new_daily_loss
        profile.version += 1
        db.add(
            RiskEvent(
                account_id=account.id,
                deployment_id=None,
                order_id=None,
                rule=RULE_RISK_PROFILE,
                decision="INFO",
                reason=f"{'; '.join(changes)} (version {before} -> {profile.version})"[:255],
                ts_utc=now_utc(),
            )
        )
        db.commit()
        db.refresh(profile)
    return profile


def set_kill_switch(db: Session, user: User, account_id: str, enabled: bool) -> RiskProfile:
    """Block new entries on this account. Exits always run, so open positions stay protected
    (D47)."""
    account = _owned_account(db, user, account_id)
    profile = _profile(db, account.id)
    if profile.kill_switch != enabled:
        profile.kill_switch = enabled
        profile.version += 1
        db.add(
            RiskEvent(
                account_id=account.id,
                deployment_id=None,
                order_id=None,
                rule=RULE_KILL_SWITCH,
                decision="INFO",
                reason=(
                    "kill switch on: new entries blocked; exits still run"
                    if enabled
                    else "kill switch off: new entries allowed"
                ),
                ts_utc=now_utc(),
            )
        )
        db.commit()
        db.refresh(profile)
        notify(kill_switch(enabled, f"account:{account.id}", account.name))
    return profile


def list_ledger(db: Session, user: User, account_id: str) -> list[CashLedger]:
    account = _owned_account(db, user, account_id)
    return list(
        db.scalars(
            select(CashLedger).where(CashLedger.account_id == account.id).order_by(CashLedger.seq)
        ).all()
    )


def list_orders(db: Session, user: User, account_id: str, limit: int = 200) -> list[Order]:
    account = _owned_account(db, user, account_id)
    return list(
        db.scalars(
            select(Order)
            .where(Order.account_id == account.id)
            .order_by(Order.decided_ts.desc())
            .limit(limit)
        ).all()
    )


def closed_trades(
    db: Session,
    user: User,
    account_id: str,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """Closed trades of an account, newest exit first, and the lots still open. The whole fill
    history is paired (an old entry can close inside the window); the window filters exits."""
    account = _owned_account(db, user, account_id)
    rows = db.execute(
        select(Execution, Order)
        .join(Order, Order.id == Execution.order_id)
        .where(Execution.account_id == account.id)
        .order_by(Execution.ts_utc, Execution.seq)
    ).all()
    fills = [
        TradeFill(
            seq=e.seq,
            order_id=o.id,
            deployment_id=o.deployment_id,
            instrument_id=e.instrument_id,
            side=e.side,
            qty=e.qty,
            price=e.price,
            fee=e.fee,
            ts=as_utc(e.ts_utc),
            reason=o.reason,
        )
        for e, o in rows
    ]
    trades, open_lots = pair_fills(fills)
    lower = None if from_ts is None else as_utc(from_ts)
    upper = None if to_ts is None else as_utc(to_ts)
    chosen = [
        t
        for t in trades
        if (lower is None or t.exit_ts >= lower) and (upper is None or t.exit_ts < upper)
    ]
    chosen.sort(key=lambda t: (t.exit_ts, t.id), reverse=True)
    return {
        "trades": chosen[:limit],
        "total": len(chosen),
        "truncated": len(chosen) > limit,
        "open": open_lots,
    }


def list_risk_events(db: Session, user: User, account_id: str, limit: int = 200) -> list[RiskEvent]:
    account = _owned_account(db, user, account_id)
    return list(
        db.scalars(
            select(RiskEvent)
            .where(RiskEvent.account_id == account.id)
            .order_by(RiskEvent.seq.desc())
            .limit(limit)
        ).all()
    )


def order_detail(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = _owned_order(db, user, order_id)
    events = list(
        db.scalars(
            select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(OrderEvent.seq)
        ).all()
    )
    executions = list(
        db.scalars(
            select(Execution).where(Execution.order_id == order.id).order_by(Execution.seq)
        ).all()
    )
    return {"order": order, "events": events, "executions": executions}


def reconcile_account(db: Session, user: User, account_id: str) -> dict[str, Any]:
    account = _owned_account(db, user, account_id)
    execs = [
        ExecRow(
            seq=e.seq,
            instrument_id=e.instrument_id,
            side=e.side,
            qty=e.qty,
            price=e.price,
            fee=e.fee,
            margin=e.margin,
            cash_model=e.cash_model,
        )
        for e in db.scalars(
            select(Execution).where(Execution.account_id == account.id).order_by(Execution.seq)
        ).all()
    ]
    ledger = [
        LedgerRow(
            seq=r.seq, entry_type=r.entry_type, amount=r.amount, balance_after=r.balance_after
        )
        for r in db.scalars(
            select(CashLedger).where(CashLedger.account_id == account.id).order_by(CashLedger.seq)
        ).all()
    ]
    positions = [
        PositionRow(
            instrument_id=p.instrument_id,
            net_qty=p.net_qty,
            avg_price=p.avg_price,
            realized_pnl=p.realized_pnl,
        )
        for p in db.scalars(select(Position).where(Position.account_id == account.id)).all()
    ]
    return reconcile(execs, ledger, positions, account.capital_allocation)


# ---------------------------------------------------------------------------
# Deployments
# ---------------------------------------------------------------------------


def create_deployment(
    db: Session,
    user: User,
    *,
    account_id: str,
    strategy_version_id: str,
    instrument_id: str,
    from_ts: datetime,
    slippage_bps: Decimal,
    contract_mode: str = "specific",
    lots: int | None = None,
    mode: str = PAPER_MODE,
    signal_source: str = "rules",
) -> PaperDeployment:
    account = _owned_account(db, user, account_id)
    if signal_source not in ("rules", "external"):
        raise ValidationError("signal_source must be rules or external")
    if contract_mode not in ("specific", "continuous"):
        raise ValidationError("contract_mode must be specific or continuous")
    if slippage_bps < 0:
        raise ValidationError("slippage_bps must not be negative")
    version = _owned_version(db, user, strategy_version_id)
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_backtest_only(dsl, "live paper trading" if mode == LIVE_MODE else "paper trading")
    refuse_signal_model(dsl, "live paper trading" if mode == LIVE_MODE else "paper trading")
    refuse_orderflow(dsl, "live paper trading" if mode == LIVE_MODE else "paper trading")
    timeframe = dsl.context.timeframe
    if timeframe == "1d":
        raise ValidationError(
            "daily timeframe is not supported by paper trading in M6; use an intraday timeframe"
        )
    instrument = db.get(Instrument, instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": instrument_id})
    from app.fx.pairs import refuse_fx_only_rules, refuse_trading

    refuse_trading(instrument, "paper trading")
    if not instrument.tradable:
        raise ValidationError(
            f"{instrument.symbol} is not tradable (for example India VIX or a test index); "
            "it is for charts and watchlists only",
            details={"instrument_id": instrument.id},
        )
    refuse_fx_only_rules(instrument, dsl.context.market_sessions)
    from app.options.run import pricer_for

    try:
        option_pricer = pricer_for(db, dsl, instrument, contract_mode)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if option_pricer is not None:
        traded_segment = "OPT"
        traded_product = "NRML"
    else:
        traded_segment = "FUT" if contract_mode == "continuous" else instrument.segment
        traded_product = "NRML" if traded_segment in ("FUT", "OPT") else "MIS"
    rejected = shorts_rejected(dsl, traded_segment, traded_product)
    if rejected:
        raise ValidationError(rejected)
    if mode not in (PAPER_MODE, LIVE_MODE):
        raise ValidationError("mode must be paper or paper-live")
    if mode == LIVE_MODE:
        from app.live.steps import validate_live_deployment
        from app.live.subscriptions import require_capacity

        validate_live_deployment(instrument=instrument, dsl=dsl, contract_mode=contract_mode)
        require_capacity(db, instrument=instrument, is_option=dsl.option is not None)
    cost_model_id = "in_fno_v1" if traded_segment in ("FUT", "OPT") else COST_MODEL_ID
    existing = db.scalar(
        select(PaperDeployment.id).where(
            PaperDeployment.account_id == account.id, PaperDeployment.instrument_id == instrument.id
        )
    )
    if existing is not None:
        raise DuplicateDeployment(
            "this account already has a deployment on this instrument",
            details={"deployment_id": existing},
        )
    dep = PaperDeployment(
        account_id=account.id,
        strategy_version_id=version.id,
        instrument_id=instrument.id,
        mode=mode,
        timeframe=timeframe,
        from_ts=as_utc(from_ts),
        slippage_bps=slippage_bps,
        cost_model_id=cost_model_id,
        enabled=True,
        engine_state_json=EngineState().to_json(),
        contract_mode=contract_mode,
        lots_override=lots,
        signal_source=signal_source,
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)
    return dep


def list_deployments(db: Session, user: User, account_id: str) -> list[PaperDeployment]:
    account = _owned_account(db, user, account_id)
    return list(
        db.scalars(
            select(PaperDeployment)
            .where(PaperDeployment.account_id == account.id)
            .order_by(PaperDeployment.created_at)
        ).all()
    )


def set_deployment_enabled(
    db: Session, user: User, deployment_id: str, enabled: bool
) -> PaperDeployment:
    dep, _ = _owned_deployment(db, user, deployment_id)
    if enabled and dep.mode == LIVE_MODE:
        from app.live.subscriptions import require_capacity

        instrument = db.get(Instrument, dep.instrument_id)
        version = db.get(StrategyVersion, dep.strategy_version_id)
        if instrument is not None and version is not None:
            dsl = StrategyDSL.model_validate(version.dsl_json)
            require_capacity(
                db,
                instrument=instrument,
                is_option=dsl.option is not None,
                exclude_deployment_id=dep.id,
            )
    dep.enabled = enabled
    db.commit()
    db.refresh(dep)
    return dep


class _Ledger:
    """Running cash balance; every movement is an append-only row (docs/04 cash_ledger)."""

    def __init__(self, db: Session, account_id: str, balance: Decimal) -> None:
        self.db = db
        self.account_id = account_id
        self.balance = balance

    def add(self, entry_type: str, amount: Decimal, order_id: str | None, ts: datetime) -> None:
        self.balance += amount
        self.db.add(
            CashLedger(
                account_id=self.account_id,
                entry_type=entry_type,
                amount=amount,
                balance_after=self.balance,
                ref_order_id=order_id,
                ts_utc=ts,
            )
        )


def _data_halt(rows: list[Candle], from_ts: datetime) -> tuple[int, list[str]] | None:
    """First in-range bar with a blocking quality flag. Bars from there on are not processed."""
    for idx, row in enumerate(rows):
        if as_utc(row.ts_utc) < from_ts:
            continue
        flags = [f for f in filter(None, row.quality_flags.split(",")) if f in BLOCKING_FLAGS]
        if flags:
            return idx, flags
    return None


def _assert_new_key(db: Session, key: str) -> None:
    if db.scalar(select(Order.id).where(Order.idempotency_key == key)) is not None:
        raise DuplicateOrder(
            "order already recorded for this decision", details={"idempotency_key": key}
        )


def _event(
    db: Session, order_id: str, event_type: str, payload: dict[str, Any], ts: datetime
) -> None:
    db.add(OrderEvent(order_id=order_id, event_type=event_type, payload_json=payload, ts_utc=ts))


def _position(db: Session, account_id: str, instrument_id: str) -> Position:
    db.flush()
    pos = db.scalar(
        select(Position).where(
            Position.account_id == account_id, Position.instrument_id == instrument_id
        )
    )
    if pos is None:
        pos = Position(
            account_id=account_id,
            instrument_id=instrument_id,
            net_qty=0,
            avg_price=ZERO,
            realized_pnl=ZERO,
        )
        db.add(pos)
        db.flush()
    return pos


def _record_fill(
    db: Session,
    dep: PaperDeployment,
    account: Account,
    instrument: Instrument,
    ev: Fill,
    ledger: _Ledger,
) -> Order:
    key = f"{dep.id}:{ev.kind}:{ev.ts.isoformat()}"
    _assert_new_key(db, key)
    order = Order(
        account_id=account.id,
        deployment_id=dep.id,
        instrument_id=instrument.id,
        mode=PAPER_MODE,
        side=ev.side,
        order_type="MARKET",
        qty=ev.qty,
        ref_price=ev.ref_price,
        status="FILLED",
        reason=ev.reason[:255],
        decided_ts=ev.ts,
        idempotency_key=key,
    )
    db.add(order)
    db.flush()
    _event(
        db,
        order.id,
        "CREATED",
        {"side": ev.side, "kind": ev.kind, "qty": ev.qty, "ref_price": str(ev.ref_price)},
        ev.ts,
    )
    _event(db, order.id, "RISK_APPROVED", {}, ev.ts)
    _event(db, order.id, "FILLED", {"price": str(ev.price), "fee": str(ev.costs.total)}, ev.ts)
    booked = instrument
    if ev.instrument_id and ev.instrument_id != instrument.id:
        found = db.get(Instrument, ev.instrument_id)
        if found is not None:
            booked = found
    order.instrument_id = booked.id
    db.add(
        Execution(
            order_id=order.id,
            account_id=account.id,
            instrument_id=booked.id,
            side=ev.side,
            qty=ev.qty,
            price=ev.price,
            fee=ev.costs.total,
            ts_utc=ev.ts,
            margin=ev.margin,
            cash_model=ev.cash_model,
        )
    )
    if ev.cash_legs:
        for entry_type, amount in ev.cash_legs:
            ledger.add(entry_type, amount, order.id, ev.ts)
    else:
        notional = ev.qty * ev.price
        ledger.add("TRADE", -notional if ev.side == "BUY" else notional, order.id, ev.ts)
        ledger.add("FEE", -ev.costs.total, order.id, ev.ts)

    pos = _position(db, account.id, booked.id)
    if ev.trade is None:
        pos.net_qty += ev.qty if ev.side == "BUY" else -ev.qty
        pos.avg_price = ev.price
    else:
        pos.net_qty += ev.qty if ev.side == "BUY" else -ev.qty
        pos.realized_pnl += ev.trade.net_pnl
        if pos.net_qty == 0:
            pos.avg_price = ZERO
    return order


def _record_reject(
    db: Session, dep: PaperDeployment, account: Account, instrument: Instrument, ev: Block
) -> Order:
    key = f"{dep.id}:REJECT:{ev.ts.isoformat()}:{ev.rule}"
    _assert_new_key(db, key)
    order = Order(
        account_id=account.id,
        deployment_id=dep.id,
        instrument_id=instrument.id,
        mode=PAPER_MODE,
        side=ev.side or "BUY",
        order_type="MARKET",
        qty=ev.qty or 0,
        ref_price=ev.price,
        status="REJECTED",
        reason=ev.reason[:255],
        decided_ts=ev.ts,
        idempotency_key=key,
    )
    db.add(order)
    db.flush()
    _event(db, order.id, "CREATED", {"side": order.side, "qty": order.qty}, ev.ts)
    _event(db, order.id, "RISK_REJECTED", {"rule": ev.rule, "reason": ev.reason}, ev.ts)
    db.add(
        RiskEvent(
            account_id=account.id,
            deployment_id=dep.id,
            order_id=order.id,
            rule=ev.rule,
            decision="REJECT",
            reason=ev.reason[:255],
            ts_utc=ev.ts,
        )
    )
    return order


def _record_block(db: Session, dep: PaperDeployment, account: Account, ev: Block) -> None:
    decision = "HALT" if ev.rule == RULE_DATA_QUALITY else "REJECT"
    db.add(
        RiskEvent(
            account_id=account.id,
            deployment_id=dep.id,
            order_id=None,
            rule=ev.rule,
            decision=decision,
            reason=ev.reason[:255],
            ts_utc=ev.ts,
        )
    )


def account_day_loss_halt(
    db: Session, account: Account, profile: RiskProfile, now: datetime
) -> tuple[str, str] | None:
    """Account daily loss limit (D84): today's realized P&L across the account's deployments."""
    day = to_ist(now).date().isoformat()
    total = ZERO
    for dep in db.scalars(
        select(PaperDeployment).where(PaperDeployment.account_id == account.id)
    ).all():
        by_day = (dep.engine_state_json or {}).get("realized_by_day", {})
        total += Decimal(str(by_day.get(day, "0")))
    if total < 0 and -total >= profile.max_daily_loss:
        return RULE_MAX_DAILY_LOSS, "account daily loss limit reached; no new entries today"
    return None


def step_deployment(db: Session, user: User, deployment_id: str) -> dict[str, Any]:
    """Process every bar that is now available after the saved cursor. Idempotent: no new bars, no
    new orders."""
    dep, account = _owned_deployment(db, user, deployment_id)
    if dep.mode == LIVE_MODE:
        raise ValidationError(
            "live deployments are stepped by the live feed runner, not manually",
            details={"deployment_id": dep.id},
        )
    if not dep.enabled:
        raise ValidationError(
            "deployment is disabled; enable it before stepping", details={"deployment_id": dep.id}
        )
    version = db.get(StrategyVersion, dep.strategy_version_id)
    if version is None:
        raise NotFoundError(
            "strategy version not found", details={"strategy_version_id": dep.strategy_version_id}
        )
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_backtest_only(dsl, "paper trading")
    refuse_signal_model(dsl, "paper trading")
    refuse_orderflow(dsl, "paper trading")
    instrument = db.get(Instrument, dep.instrument_id)
    if instrument is None:
        raise NotFoundError("instrument not found", details={"instrument_id": dep.instrument_id})
    from app.options.run import bars_from_rows, pricer_for, underlying_rows

    try:
        option_pricer = pricer_for(db, dsl, instrument, dep.contract_mode)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    traded_segment = (
        "OPT"
        if option_pricer is not None
        else ("FUT" if dep.contract_mode == "continuous" else instrument.segment)
    )
    cost_model: CostModel | FnOCostModel | None
    if dep.cost_model_id == "in_fno_v1":
        from app.fno.costs import fno_cost_model

        cost_model = fno_cost_model("OPT" if traded_segment == "OPT" else "FUT")
    else:
        cost_model = equity_cost_model(dep.cost_model_id)
    if cost_model is None:
        raise ValidationError("unknown cost model", details={"cost_model": dep.cost_model_id})

    now = now_utc()
    if option_pricer is not None:
        rows = underlying_rows(db, option_pricer.underlying, dep.timeframe, now, now)
        fno_bars = bars_from_rows(rows)
        fno_quotes = None
        fno_underlying = option_pricer.underlying
    elif traded_segment in ("FUT", "OPT"):
        from app.fno.series import load_continuous, load_specific

        try:
            loaded = (
                load_continuous(db, instrument, dep.timeframe, now, now)
                if dep.contract_mode == "continuous"
                else load_specific(db, instrument, dep.timeframe, now, now)
            )
        except ValueError as exc:
            raise ValidationError(str(exc), details={"deployment_id": dep.id}) from exc
        rows = sorted(loaded.rows, key=lambda r: as_utc(r.ts_utc))
        fno_bars = loaded.bars
        fno_quotes = loaded.quotes
        fno_underlying = loaded.underlying
    else:
        ensure_market_data(db, instrument, now)
        rows = list(
            db.scalars(
                select(Candle)
                .where(Candle.instrument_id == instrument.id, Candle.timeframe == dep.timeframe)
                .order_by(Candle.ts_utc.asc())
            ).all()
        )
        fno_bars = None
        fno_quotes = None
        fno_underlying = ""
    from_ts = as_utc(dep.from_ts)
    halt = _data_halt(rows, from_ts)
    usable = rows if halt is None else rows[: halt[0]]
    if fno_bars is not None:
        halt_ts = as_utc(rows[halt[0]].ts_utc) if halt is not None else None
        bars = [b for b in fno_bars if halt_ts is None or b.ts < halt_ts]
    else:
        bars = [
            Bar(
                ts=as_utc(r.ts_utc),
                open=r.open,
                high=r.high,
                low=r.low,
                close=r.close,
                volume=r.volume,
            )
            for r in usable
        ]

    state = EngineState.from_json(dep.engine_state_json)
    data_halted_at = None
    if halt is not None:
        idx, flags = halt
        halt_ts = as_utc(rows[idx].ts_utc)
        data_halted_at = halt_ts.isoformat()
        if state.data_halt_ts != halt_ts:
            state.data_halt_ts = halt_ts
            db.add(
                RiskEvent(
                    account_id=account.id,
                    deployment_id=dep.id,
                    order_id=None,
                    rule=RULE_DATA_QUALITY,
                    decision="HALT",
                    reason=f"blocking data flags {','.join(flags)}; "
                    "processing stopped before this bar",
                    ts_utc=halt_ts,
                )
            )

    profile = _profile(db, account.id)
    other_open = (
        db.scalar(
            select(func.count())
            .select_from(Position)
            .where(
                Position.account_id == account.id,
                Position.instrument_id != instrument.id,
                Position.net_qty != 0,
            )
        )
        or 0
    )
    day_loss_halt = account_day_loss_halt(db, account, profile, now)
    limits = RiskLimits(
        kill_switch=entries_killed(db, profile),
        max_order_qty=profile.max_order_qty,
        max_notional=None if traded_segment in ("FUT", "OPT") else profile.max_notional,
        max_open_positions=profile.max_open_positions,
        other_open_positions=int(other_open),
        entries_halt_rule=day_loss_halt[0] if day_loss_halt else None,
        entries_halt_reason=day_loss_halt[1] if day_loss_halt else "",
        max_trade_loss=profile.max_trade_loss if profile.max_trade_loss > 0 else None,
    )
    cash = ledger_balance(db, account.id)
    if traded_segment in ("FUT", "OPT"):
        from app.fno.catalog import lot_on
        from app.fno.margin import margin_model_from_config
        from app.fno.rates import rate
        from app.fno.underlyings import config_lot_size

        lot_for_underlying: Callable[[date, str], int] | None = None
        if fno_underlying:

            def lot_for_underlying(day: date, iid: str, name: str = fno_underlying) -> int:
                return lot_on(db, name, day, iid)

        config = SimConfig(
            initial_capital=cash,
            slippage_bps=dep.slippage_bps,
            lot_size=(
                config_lot_size(
                    db,
                    fno_underlying,
                    data_source="synthetic"
                    if instrument.data_source not in ("scrip_master", "fx_mt5")
                    else "real",
                    fallback=instrument.lot_size if instrument.segment in ("FUT", "OPT") else None,
                )
                if fno_underlying
                else instrument.lot_size
            ),
            tick_size=instrument.tick_size,
            cost_model=cost_model,
            segment=traded_segment,
            product="NRML",
            expiry_date=None if dep.contract_mode == "continuous" else instrument.expiry_date,
            underlying=fno_underlying,
            no_entry_days_before_expiry=int(str(rate("no_entry_days_before_expiry"))),
            margin_model=margin_model_from_config(),
            quotes=fno_quotes,
            lot_on=lot_for_underlying,
            lots_override=dep.lots_override,
            option_pricer=option_pricer,
        )
    else:
        config = SimConfig(
            initial_capital=cash,
            slippage_bps=dep.slippage_bps,
            lot_size=instrument.lot_size,
            tick_size=instrument.tick_size,
            cost_model=cost_model,
        )
    from app.signals import service as signal_service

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
        # No lot size on a bar's date: refuse the step (422), keep the saved cursor unchanged.
        db.rollback()
        raise ValidationError(str(exc), details={"rule": RULE_LOT_SIZE}) from exc
    except SimulationError as exc:
        db.rollback()
        raise ValidationError(str(exc)) from exc
    if queued:
        signal_service.settle(
            queued[0], queued[1], bars, cursor_before=cursor_before, cursor_after=state.cursor_ts
        )

    return _persist_run(
        db,
        dep,
        account,
        instrument,
        state,
        result,
        cash,
        rows=len(rows),
        bars=len(bars),
        data_halted_at=data_halted_at,
    )


def _persist_run(
    db: Session,
    dep: PaperDeployment,
    account: Account,
    instrument: Instrument,
    state: EngineState,
    result: AdvanceResult,
    cash: Decimal,
    *,
    rows: int,
    bars: int,
    data_halted_at: str | None,
) -> dict[str, Any]:
    """Write one engine run: orders, executions, positions, ledger, risk events, saved state."""
    ledger = _Ledger(db, account.id, cash)
    order_ids: list[str] = []
    filled = rejected = blocked = 0
    for ev in result.events:
        if isinstance(ev, Fill):
            order = _record_fill(db, dep, account, instrument, ev, ledger)
            order_ids.append(order.id)
            filled += 1
        elif isinstance(ev, Notice):
            db.add(
                RiskEvent(
                    account_id=account.id,
                    deployment_id=dep.id,
                    order_id=None,
                    rule=ev.rule,
                    decision=ev.decision,
                    reason=ev.reason[:255],
                    ts_utc=ev.ts,
                )
            )
        elif ev.side is not None:
            order = _record_reject(db, dep, account, instrument, ev)
            order_ids.append(order.id)
            rejected += 1
        else:
            _record_block(db, dep, account, ev)
            blocked += 1

    if ledger.balance != result.cash:
        db.rollback()
        raise RuntimeError("paper ledger cash diverged from the engine; step rolled back")

    dep.engine_state_json = state.to_json()
    db.commit()
    return {
        "deployment_id": dep.id,
        "bars_available": rows,
        "bars_used": bars,
        "processed": result.processed,
        "cursor_ts": state.cursor_ts.isoformat() if state.cursor_ts else None,
        "filled": filled,
        "rejected": rejected,
        "blocked": blocked,
        "order_ids": order_ids,
        "data_halted_at": data_halted_at,
        "cash": str(money(result.cash)),
    }
