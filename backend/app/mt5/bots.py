"""MT5 strategy bots: deployments, ownership of positions, sizing and results (docs/29 section 13).

A deployment is a pinned strategy version running on one symbol and timeframe of a demo account.
The rules are the existing immutable JSON strategy; nothing here evaluates code. State is derived
from stored rows (the bot's own orders, the terminal's position snapshot and the deals), so a
restart loses nothing. A bot manages only the positions it opened, found by the tag of its own
order ids in the position's comment, never by symbol alone.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.backtest.simulator import atr_indicator_id
from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc
from app.db.models import (
    Mt5Approval,
    Mt5BotEvent,
    Mt5Connection,
    Mt5Deal,
    Mt5Decision,
    Mt5Deployment,
    Mt5Order,
    Mt5Signal,
    Mt5Symbol,
    Strategy,
    StrategyVersion,
    TelegramLink,
    TelegramMessage,
    User,
)
from app.mt5 import clean, history, risk, service, signals, symbols
from app.mt5 import orders as order_flow
from app.strategies.checks_v15 import refuse_backtest_only
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import lookback
from app.strategies.orderflow import refuse_orderflow

MODES = ("approval", "auto")
SIZINGS = ("fixed_lots", "risk_percent")
ON_STOP = ("keep", "close")
MAX_RUNNING = 10  # starting or running deployments on one connection
ACTIVE = ("starting", "running")
LIVE = ("starting", "running", "paused")
MAX_RISK_PERCENT = Decimal("10")
MIN_BARS = 100
MARGIN_BARS = 50
MAX_BARS_NEEDED = 5000
TLB_WINDOW = 1500  # bars a signal model reads (the same as the chart overlay)
SINGLE_POSITION_MODES = ("netting", "exchange")
APPROVAL_TTL = timedelta(seconds=60)
LATE_CAP = timedelta(minutes=10)
HUNDRED = Decimal(100)
ZERO = Decimal(0)


class BotsOff(AppError):
    code = "MT5_BOTS_DISABLED"
    http_status = 409


class BotConflict(AppError):
    code = "MT5_BOT_CONFLICT"
    http_status = 409


def source_of(dep: Mt5Deployment) -> str:
    return f"{order_flow.BOT_SOURCE}{dep.id}"


def late_window(timeframe: str) -> timedelta:
    """How long after its close a bar may arrive and still be acted on: a sixth of the timeframe,
    so 10 seconds for M1, and never more than 10 minutes."""
    return min(timedelta(seconds=history.TIMEFRAMES[timeframe][1] // 6), LATE_CAP)


# ------------------------------------------------------------------ what a deployment asks for


@dataclass(frozen=True)
class Params:
    strategy_version_id: str
    symbol: str
    timeframe: str
    sizing_method: str
    sizing_value: Decimal
    mode: str
    max_open_positions: int
    max_trades_per_day: int | None
    daily_loss_limit: Decimal | None
    on_stop: str
    label: str
    signal_source: str = signals.RULES


def _decimal(raw: Any, name: str) -> Decimal:
    return Decimal(clean.amount(raw, name))


def parse_params(raw: dict[str, Any]) -> Params:
    sizing = raw.get("sizing")
    if not isinstance(sizing, dict) or sizing.get("method") not in SIZINGS:
        raise ValidationError(f"sizing.method must be one of {', '.join(SIZINGS)}")
    value = _decimal(sizing.get("value"), "sizing.value")
    if value <= ZERO:
        raise ValidationError("sizing.value must be more than 0")
    if sizing["method"] == "risk_percent" and value > MAX_RISK_PERCENT:
        raise ValidationError(f"a bot may risk at most {MAX_RISK_PERCENT} percent of the balance")
    mode = raw.get("mode", "approval")
    if mode not in MODES:
        raise ValidationError(f"mode must be one of {', '.join(MODES)}")
    on_stop = raw.get("on_stop", "keep")
    if on_stop not in ON_STOP:
        raise ValidationError(f"on_stop must be one of {', '.join(ON_STOP)}")
    timeframe = raw.get("timeframe")
    if timeframe not in history.TIMEFRAMES:
        raise ValidationError(f"timeframe must be one of {', '.join(history.TIMEFRAMES)}")
    limit = raw.get("daily_loss_limit")
    loss = None if limit is None else _decimal(limit, "daily_loss_limit")
    if loss is not None and loss <= ZERO:
        raise ValidationError("daily_loss_limit must be more than 0")
    trades = raw.get("max_trades_per_day")
    signal_source = raw.get("signal_source", signals.RULES)
    if signal_source not in signals.SIGNAL_SOURCES:
        raise ValidationError(f"signal_source must be one of {', '.join(signals.SIGNAL_SOURCES)}")
    return Params(
        strategy_version_id=clean.text(raw.get("strategy_version_id"), "strategy_version_id", 64),
        symbol=clean.symbol_name(raw.get("symbol"), "symbol"),
        timeframe=timeframe,
        sizing_method=sizing["method"],
        sizing_value=value,
        mode=mode,
        max_open_positions=clean.whole(
            raw.get("max_open_positions", 1), "max_open_positions", 1, 10
        ),
        max_trades_per_day=None
        if trades is None
        else clean.whole(trades, "max_trades_per_day", 1, 1000),
        daily_loss_limit=loss,
        on_stop=on_stop,
        label=clean.text(raw.get("label", ""), "label", 64) if raw.get("label") else "",
        signal_source=signal_source,
    )


def load_strategy(
    db: Session, user: User, version_id: str
) -> tuple[StrategyVersion, Strategy, StrategyDSL]:
    """The user's own strategy version as a parsed document. Features that run in the backtest
    only stay refused (BACKTEST_ONLY_FEATURE), and so does anything this runner cannot carry out."""
    version = db.get(StrategyVersion, version_id)
    strategy = None if version is None else db.get(Strategy, version.strategy_id)
    if version is None or strategy is None or strategy.user_id != user.id:
        raise NotFoundError("strategy version not found", details={"id": version_id})
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_backtest_only(dsl, "an MT5 bot")
    refuse_orderflow(dsl, "an MT5 bot")
    if dsl.option is not None:
        raise ValidationError("an option selector is for Indian options; an MT5 bot cannot use it")
    if dsl.signal_model is not None:  # the model decides entries, stops and targets (section 14)
        return version, strategy, dsl
    if dsl.risk.trailing_stop.enabled:
        raise ValidationError("a trailing stop is not supported by MT5 bots yet")
    methods = {dsl.risk.stop_loss.method} | ({dsl.risk.target.method} if dsl.risk.target else set())
    if "atr" in methods and atr_indicator_id(dsl) is None:
        raise ValidationError("an ATR stop or target needs an ATR indicator in the strategy")
    return version, strategy, dsl


def check_model_account(dsl: StrategyDSL, row: Mt5Connection) -> None:
    """A netting or exchange account holds one position per symbol, so a model that trades both
    directions (a long and a short may be open together) cannot run there."""
    model = dsl.signal_model
    mode = (row.account_json or {}).get("margin_mode")
    if model is not None and model.direction == "both" and mode in SINGLE_POSITION_MODES:
        raise BotConflict(
            f"this is a {mode} account, which holds one position per symbol: the model's "
            'direction "both" is refused here; use "long" or "short"'
        )


def bars_needed(dsl: StrategyDSL) -> int:
    if dsl.signal_model is not None:
        return TLB_WINDOW
    return min(max(lookback(dsl) + MARGIN_BARS, MIN_BARS), MAX_BARS_NEEDED)


def check_symbol(db: Session, row: Mt5Connection, p: Params) -> Mt5Symbol:
    sym = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == p.symbol)
    )
    if sym is None or not sym.active:
        raise ValidationError("the symbol does not exist or is not active on this connection")
    if p.sizing_method == "fixed_lots":
        v = p.sizing_value
        if not sym.volume_min <= v <= sym.volume_max or (v - sym.volume_min) % sym.volume_step:
            raise ValidationError(
                f"{clean.show(v)} lots does not fit {clean.show(sym.volume_min)} to "
                f"{clean.show(sym.volume_max)} in steps of {clean.show(sym.volume_step)}"
            )
    return sym


def check_signal_source(dsl: StrategyDSL, p: Params) -> None:
    """An outside-signal bot (D155) takes its entries from requests, so a strategy that makes its
    own entries from a built-in model cannot be one."""
    if p.signal_source == signals.EXTERNAL and dsl.signal_model is not None:
        raise ValidationError(
            "a strategy with a built-in signal model makes its own entries; "
            "choose a rules strategy for a bot that takes outside signals"
        )


def need_demo(row: Mt5Connection) -> None:
    demo = service.is_demo(row)
    if demo is None:
        raise BotConflict("the bridge has not checked in yet")
    if not demo:
        raise BotConflict("bots run on a demo account only; this account is not a demo account")


def create(db: Session, user: User, row: Mt5Connection, p: Params, now: datetime) -> Mt5Deployment:
    need_demo(row)
    version, _strategy, dsl = load_strategy(db, user, p.strategy_version_id)
    check_symbol(db, row, p)
    check_model_account(dsl, row)
    check_signal_source(dsl, p)
    dep = Mt5Deployment(
        connection_id=row.id,
        strategy_version_id=version.id,
        label=p.label,
        symbol=p.symbol,
        timeframe=p.timeframe,
        sizing_method=p.sizing_method,
        sizing_value=p.sizing_value,
        mode=p.mode,
        max_open_positions=p.max_open_positions,
        max_trades_per_day=p.max_trades_per_day,
        daily_loss_limit=p.daily_loss_limit,
        on_stop=p.on_stop,
        signal_source=p.signal_source,
        status="stopped",
        status_note="",
        bars_needed=bars_needed(dsl),
        created_at=now,
    )
    db.add(dep)
    db.commit()
    return dep


# ------------------------------------------------------------------ the checks that will apply

CHECK_TEXT: tuple[tuple[str, str], ...] = (
    ("server_switch", "MT5_ORDERS_ENABLED is true on the server"),
    ("bots_switch", "MT5_BOTS_ENABLED is true on the server"),
    ("signals_switch", "MT5_SIGNALS_ENABLED is true on the server (outside-signal bots)"),
    ("account_demo", "the account is a demo account (the app and the bridge both check)"),
    ("bridge_online", "the bridge checked in under 3 seconds ago"),
    ("terminal_trading_allowed", "the terminal is connected and allows trading"),
    ("bridge_trading_on", "the bridge's InpAllowTrading input is on"),
    ("kill_switch", "the kill switch is off (it pauses every bot's entries)"),
    ("symbol_allowed", "the symbol is on the allowed list (the watch list unless set)"),
    ("symbol_tradable", "the broker allows the side on the symbol, inside its trading hours"),
    ("quote_fresh", "the price was reported under 3 seconds ago"),
    ("volume_valid", "the lots fit the symbol's minimum, maximum and step"),
    ("max_lots_per_order", "within the account's lots per order"),
    ("max_open_positions", "within the account's open positions, bots and manual orders together"),
    ("max_total_lots", "within the account's total lots"),
    ("stop_required", "a stop loss is sent with every entry"),
    ("stop_loss_side", "the stop loss and target are on the right side, far enough away"),
    ("daily_loss_limit", "the account's daily loss limit is not reached"),
)


def requirements(db: Session, row: Mt5Connection, dsl: StrategyDSL, p: Params) -> dict[str, Any]:
    """What the create screen shows: the history a start will load and the checks every order of
    the bot goes through."""
    needed = bars_needed(dsl)
    seconds = history.TIMEFRAMES[p.timeframe][1]
    return {
        "bars_needed": needed,
        "history_days": round(needed * seconds / 86400 * 2 + 3),
        "late_window_seconds": int(late_window(p.timeframe).total_seconds()),
        "checks": [
            {"name": n, "text": t}
            for n, t in CHECK_TEXT
            if n != "signals_switch" or p.signal_source == signals.EXTERNAL
        ],
        "bot_checks": [
            *(
                [
                    "entries come only from outside signals (Telegram); the strategy's entry "
                    "rules are not used",
                    "a signal is decided at the close of the bar it arrived in, or dropped",
                    "the stop loss, target and lots are this bot's own, never the message's",
                ]
                if p.signal_source == signals.EXTERNAL
                else []
            ),
            f"at most {p.max_open_positions} open position(s) of this bot",
            "a bot manages only the positions it opened",
            "entries only when the closed bar arrives within the late window",
            f"approval mode: the order waits {int(APPROVAL_TTL.total_seconds())} seconds for you"
            if p.mode == "approval"
            else "auto mode: the order is sent at once, after the checks",
        ],
        "margin_mode": (row.account_json or {}).get("margin_mode"),
    }


# ------------------------------------------------------------------ start, pause, stop


def _event(
    db: Session,
    dep: Mt5Deployment,
    kind: str,
    text: str,
    now: datetime,
    order_id: str | None = None,
) -> None:
    db.add(Mt5BotEvent(deployment_id=dep.id, at=now, kind=kind, text=text[:200], order_id=order_id))


def drop_waiting(db: Session, dep: Mt5Deployment, now: datetime, why: str) -> None:
    dropped = 0
    for a in db.scalars(
        select(Mt5Approval).where(
            Mt5Approval.deployment_id == dep.id, Mt5Approval.status == "waiting"
        )
    ):
        a.status = "expired"
        a.decided_at = now
        dropped += 1
    if dropped:
        _event(db, dep, "approvals_dropped", why, now)


def start(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> Mt5Deployment:
    """Load the history the rules need, then run. A bot cannot start without it. The checks run
    under the connection lock, so two starts cannot both pass the same limit."""
    with order_flow.connection_lock(db, row):
        db.refresh(dep)
        return _start_locked(db, row, dep, now)


def _start_locked(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime
) -> Mt5Deployment:
    settings = get_settings()
    if not settings.mt5_bots_enabled:
        raise BotsOff("bots are switched off at the server (MT5_BOTS_ENABLED)")
    if not settings.mt5_orders_enabled:
        raise BotsOff("orders are switched off at the server (MT5_ORDERS_ENABLED); bots need them")
    if signals.is_external(dep) and not settings.mt5_signals_enabled:
        raise BotsOff(signals.SWITCH_OFF)
    if dep.status in ACTIVE:
        raise BotConflict(f"the bot is already {dep.status}")
    need_demo(row)
    if service.state_of(row, now) != "online":
        raise BotConflict("the bridge is offline")
    margin_mode = (row.account_json or {}).get("margin_mode")
    if margin_mode is None:
        raise BotConflict(
            "the bridge does not report the account's margin mode; update it to 0.4.0"
        )
    others = list(
        db.scalars(
            select(Mt5Deployment).where(
                Mt5Deployment.connection_id == row.id,
                Mt5Deployment.status.in_(ACTIVE),
                Mt5Deployment.id != dep.id,
            )
        )
    )
    if len(others) >= MAX_RUNNING:
        raise BotConflict(f"at most {MAX_RUNNING} bots run on one connection")
    if margin_mode in SINGLE_POSITION_MODES and any(o.symbol == dep.symbol for o in others):
        raise BotConflict(
            f"this is a {margin_mode} account: only one bot may run on {dep.symbol}; "
            "another bot already does"
        )
    if margin_mode in SINGLE_POSITION_MODES:
        # A paused or stopped bot that still holds a position (or has an order on its way) keeps
        # the symbol's one position, so another bot may not start on it.
        for held in db.scalars(
            select(Mt5Deployment).where(
                Mt5Deployment.connection_id == row.id,
                Mt5Deployment.symbol == dep.symbol,
                Mt5Deployment.id != dep.id,
                Mt5Deployment.status.in_(("paused", "stopped")),
            )
        ):
            if owned(db, row, held).count > 0:
                raise BotConflict(
                    f"this is a {margin_mode} account: bot {held.label or held.id[:8]} "
                    f"({held.status}) still holds a position on {dep.symbol}"
                )
    version = db.get(StrategyVersion, dep.strategy_version_id)
    assert version is not None
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse_backtest_only(dsl, "an MT5 bot")
    refuse_orderflow(dsl, "an MT5 bot")
    check_model_account(dsl, row)
    sym = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == dep.symbol)
    )
    if sym is None or not sym.active:
        raise BotConflict(f"{dep.symbol} is not an active symbol of this connection")
    if dep.symbol not in symbols.watch_names(db, row):
        raise BotConflict(f"{dep.symbol} must be on the watch list so that its price arrives")
    seconds = history.TIMEFRAMES[dep.timeframe][1]
    span = timedelta(seconds=dep.bars_needed * seconds * 2) + timedelta(days=3)
    max_span = timedelta(seconds=history.MAX_BARS * seconds)
    request = history.create_request(
        db,
        row,
        symbol=dep.symbol,
        timeframe=dep.timeframe,
        start=now - min(span, max_span - timedelta(seconds=seconds)),
        end=now,
        now=now,
    )
    dep.status = "starting"
    dep.status_note = f"loading {dep.bars_needed} bars of history"
    dep.warmup_request_id = request.id
    dep.gap_from = dep.gap_to = None
    dep.gap_request_id = None
    dep.started_at = now
    dep.stopped_at = None
    _event(db, dep, "started", "start requested; loading history", now)
    db.commit()
    return dep


def pause(db: Session, dep: Mt5Deployment, now: datetime) -> Mt5Deployment:
    if dep.status not in LIVE:
        raise BotConflict(f"the bot is {dep.status}, not running")
    dep.status = "paused"
    dep.status_note = "paused by the owner; open positions are kept, resting orders are cancelled"
    drop_waiting(db, dep, now, "paused: waiting approvals dropped")
    signals.drop_queued(db, dep, "the bot was paused; the signal is dropped", now)
    row = db.get(Mt5Connection, dep.connection_id)
    if row is not None:
        risk.cancel_queued_openings(db, row, "the bot was paused", now, source_of(dep))
    _event(db, dep, "paused", "paused by the owner", now)
    db.commit()
    return dep


def stop(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> list[Mt5Order]:
    """Stop the bot. With on_stop "close", each of its open positions gets a close order, through
    the same order function and checks as any other order."""
    dep.status = "stopped"
    dep.status_note = "stopped by the owner"
    dep.stopped_at = now
    dep.warmup_request_id = dep.gap_request_id = None
    dep.gap_from = dep.gap_to = None
    drop_waiting(db, dep, now, "stopped: waiting approvals dropped")
    signals.drop_queued(db, dep, "the bot was stopped; the signal is dropped", now)
    risk.cancel_queued_openings(db, row, "the bot was stopped", now, source_of(dep))
    _event(db, dep, "stopped", f"stopped by the owner; on_stop is {dep.on_stop}", now)
    db.commit()
    placed: list[Mt5Order] = []
    if dep.on_stop == "close":
        for position in owned(db, row, dep).positions:
            placed.append(
                order_flow.place(
                    db,
                    row,
                    order_flow.OrderRequest(
                        action="close_position", position_ticket=position["ticket"]
                    ),
                    now,
                    source_of(dep),
                )
            )
    return placed


def remove(db: Session, dep: Mt5Deployment) -> None:
    """Remove a stopped bot with its decisions. Its orders stay in the order log."""
    if dep.status in LIVE:
        raise BotConflict("stop the bot before deleting it")
    for model in (Mt5Approval, Mt5BotEvent, Mt5Decision, Mt5Signal):
        db.execute(delete(model).where(model.deployment_id == dep.id))
    # A Telegram link that fed this bot has nothing left to feed: it goes, with its message log.
    links = select(TelegramLink.id).where(TelegramLink.mt5_deployment_id == dep.id)
    db.execute(delete(TelegramMessage).where(TelegramMessage.link_id.in_(links)))
    db.execute(delete(TelegramLink).where(TelegramLink.mt5_deployment_id == dep.id))
    db.delete(dep)
    db.commit()


def get(db: Session, row: Mt5Connection, deployment_id: str) -> Mt5Deployment:
    dep = db.get(Mt5Deployment, deployment_id)
    if dep is None or dep.connection_id != row.id:
        raise NotFoundError("bot not found", details={"id": deployment_id})
    return dep


# ------------------------------------------------------------------ what a bot owns


@dataclass
class Owned:
    positions: list[dict[str, Any]]  # open at the terminal, found by the tag of the bot's order
    unseen: int  # carried out, not yet in the terminal's position list
    pending: int  # entry orders still on their way, and entries waiting for approval

    @property
    def count(self) -> int:
        return len(self.positions) + self.unseen + self.pending


def entry_orders(db: Session, dep: Mt5Deployment) -> list[Mt5Order]:
    return list(
        db.scalars(
            select(Mt5Order)
            .where(Mt5Order.source == source_of(dep), Mt5Order.action.in_(("market", "limit")))
            .order_by(Mt5Order.created_at)
        )
    )


def owned(db: Session, row: Mt5Connection, dep: Mt5Deployment) -> Owned:
    """The positions this bot opened: an entry order's tag in a position's comment. A position
    with the same symbol that the bot did not open is not its own."""
    positions = list(row.positions_json or [])
    seen = None if row.snapshot_at is None else as_utc(row.snapshot_at)
    out = Owned([], 0, 0)
    for order in entry_orders(db, dep):
        if order.status in ("rejected", "expired", "cancelled"):
            continue
        found = next((p for p in positions if order.tag in p["comment"]), None)
        resting = order.action == "limit" and any(
            order.tag in o["comment"] for o in (row.orders_json or [])
        )
        if found is not None:
            out.positions.append(found)
        elif resting:
            out.pending += 1  # a limit order waiting at the broker
        elif order.status in order_flow.IN_FLIGHT:
            out.pending += 1
        elif (
            order.status == "done"
            and order.finished_at is not None
            and (seen is None or as_utc(order.finished_at) > seen)
        ):
            out.unseen += 1
    waiting = db.scalar(
        select(func.count(Mt5Approval.id)).where(
            Mt5Approval.deployment_id == dep.id,
            Mt5Approval.status == "waiting",
            Mt5Approval.action == "enter",
        )
    )
    out.pending += int(waiting or 0)
    return out


def trades_today(db: Session, dep: Mt5Deployment, now: datetime) -> int:
    """Entries made today (UTC). A limit order counts once it has filled, not while it rests or
    after it was cancelled."""
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    count = 0
    for o in entry_orders(db, dep):
        if o.status in ("rejected", "expired", "cancelled") or as_utc(o.created_at) < start:
            continue
        if o.action == "limit":
            filled = db.scalar(
                select(Mt5Deal.id).where(
                    Mt5Deal.entry == "in",
                    Mt5Deal.comment.contains(o.tag),
                    Mt5Deal.symbol == o.symbol,
                )
            )
            if filled is None:
                continue
        count += 1
    return count


# ------------------------------------------------------------------ stops, targets and size


@dataclass(frozen=True)
class Levels:
    sl: Decimal
    tp: Decimal | None
    stop_distance: Decimal


def _round(value: Decimal, tick: Decimal, rounding: str) -> Decimal:
    return (value / tick).to_integral_value(rounding=rounding) * tick


def levels(
    dsl: StrategyDSL, side: str, ref: Decimal, atr: Decimal | None, sym: Mt5Symbol
) -> Levels | str:
    """The stop loss and take profit prices for an entry at `ref` (the ask for a buy, the bid for
    a sell), from the strategy's risk block. A stop is rounded away from the price and a target
    toward it, to the symbol's tick; the text is the reason there are none."""
    stop, target = dsl.risk.stop_loss, dsl.risk.target

    def distance(method: str, value: Decimal) -> Decimal | str:
        if method == "percent":
            return ref * value / HUNDRED
        if method == "points":
            return value
        if atr is None:
            return "the ATR value is not available yet"
        return value * atr

    gap = distance(stop.method, stop.value)
    if isinstance(gap, str):
        return gap
    tick = sym.tick_size if sym.tick_size > ZERO else sym.point
    far = ROUND_FLOOR if side == "buy" else ROUND_CEILING
    sl = _round(ref - gap if side == "buy" else ref + gap, tick, far)
    per_unit = abs(ref - sl)
    if per_unit <= ZERO or sl <= ZERO:
        return "the stop distance is not valid"
    tp: Decimal | None = None
    if target is not None:
        reach = (
            target.value * per_unit
            if target.method == "rr"
            else distance(target.method, target.value)
        )
        if isinstance(reach, str):
            return reach
        tp = _round(ref + reach if side == "buy" else ref - reach, tick, far)
        if tp <= ZERO:
            return "the target is not valid"
    return Levels(sl=sl, tp=tp, stop_distance=per_unit)


def lots_for(
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    sym: Mt5Symbol,
    balance: Decimal,
    stop_distance: Decimal,
) -> Decimal | str:
    """Lots for an entry, rounded down to the symbol's step. Fixed lots, or the percent of the
    balance lost if the stop is hit, using the symbol's tick value (account currency per tick)."""
    if dep.sizing_method == "fixed_lots":
        return dep.sizing_value
    tick = sym.tick_size if sym.tick_size > ZERO else sym.point
    if tick <= ZERO or sym.volume_step <= ZERO:
        return "the symbol's tick size or volume step is not usable for risk sizing"
    ticks = stop_distance / tick
    loss_per_lot = ticks * sym.tick_value
    if loss_per_lot <= ZERO:
        return "the symbol's tick value is not usable for risk sizing"
    cash = balance * dep.sizing_value / HUNDRED
    cap = dsl.risk.max_risk_per_trade
    if cap is not None:
        cash = min(cash, cap)
    lots = cash / loss_per_lot
    steps = (lots / sym.volume_step).to_integral_value(rounding=ROUND_FLOOR)
    lots = min(steps * sym.volume_step, sym.volume_max)
    if lots < sym.volume_min:
        return (
            f"risking {clean.show(cash.quantize(Decimal('0.01'), ROUND_HALF_UP))} on a stop "
            f"{clean.show(stop_distance)} away is less than the minimum lot "
            f"{clean.show(sym.volume_min)}"
        )
    return lots


# ------------------------------------------------------------------ results from the deals


@dataclass
class Trade:
    position_id: int
    side: str
    volume: Decimal
    opened_ms: int
    closed_ms: int | None
    open_price: Decimal
    close_price: Decimal | None
    profit: Decimal
    swap: Decimal
    commission: Decimal
    entry_order_id: str

    @property
    def net(self) -> Decimal:
        return self.profit + self.swap + self.commission


def trades(db: Session, row: Mt5Connection, dep: Mt5Deployment) -> list[Trade]:
    """The bot's trades, from the stored deals: a deal whose comment holds the tag of one of the
    bot's entry orders opened the position; every deal of that position belongs to the trade."""
    tags = {o.tag: o for o in entry_orders(db, dep) if o.status == "done"}
    if not tags:
        return []
    opening = db.scalars(
        select(Mt5Deal).where(
            Mt5Deal.connection_id == row.id,
            Mt5Deal.entry == "in",
            Mt5Deal.comment.like(f"{order_flow.tag_for('')}%"),
        )
    )
    by_position: dict[int, str] = {}
    for deal in opening:
        tag = next((t for t in tags if t in deal.comment), None)
        if tag is not None:
            by_position[deal.position_id] = tags[tag].id
    if not by_position:
        return []
    deals: dict[int, list[Mt5Deal]] = defaultdict(list)
    for deal in db.scalars(
        select(Mt5Deal)
        .where(Mt5Deal.connection_id == row.id, Mt5Deal.position_id.in_(list(by_position)))
        .order_by(Mt5Deal.time_msc)
    ):
        deals[deal.position_id].append(deal)
    out: list[Trade] = []
    for position_id, entry_id in by_position.items():
        ins = [d for d in deals[position_id] if d.entry == "in"]
        outs = [d for d in deals[position_id] if d.entry != "in"]
        if not ins:
            continue
        in_volume = sum((d.volume for d in ins), ZERO)
        out_volume = sum((d.volume for d in outs), ZERO)
        closed = bool(outs) and out_volume >= in_volume
        out.append(
            Trade(
                position_id=position_id,
                side="buy" if ins[0].type == "buy" else "sell",
                volume=in_volume,
                opened_ms=ins[0].time_msc,
                closed_ms=outs[-1].time_msc if closed else None,
                open_price=ins[0].price,
                close_price=outs[-1].price if closed else None,
                profit=sum((d.profit for d in deals[position_id]), ZERO),
                swap=sum((d.swap for d in deals[position_id]), ZERO),
                commission=sum((d.commission for d in deals[position_id]), ZERO),
                entry_order_id=entry_id,
            )
        )
    return sorted(out, key=lambda t: t.opened_ms)


def floating(row: Mt5Connection, positions: list[dict[str, Any]]) -> Decimal:
    return sum((Decimal(p["profit"]) + Decimal(p["swap"]) for p in positions), ZERO)


def today_result(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime
) -> tuple[Decimal, Decimal]:
    """(closed today, floating) in account currency, the day being the UTC day."""
    start_ms = int(datetime(now.year, now.month, now.day, tzinfo=UTC).timestamp() * 1000)
    closed = sum(
        (
            t.net
            for t in trades(db, row, dep)
            if t.closed_ms is not None and t.closed_ms >= start_ms
        ),
        ZERO,
    )
    return closed, floating(row, owned(db, row, dep).positions)


def results(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> dict[str, Any]:
    all_trades = trades(db, row, dep)
    shut = [t for t in all_trades if t.closed_ms is not None]
    wins = [t for t in shut if t.net > ZERO]
    nets = [t.net for t in shut]
    closed_today, open_floating = today_result(db, row, dep, now)
    currency = (row.account_json or {}).get("currency", "")

    def money(value: Decimal) -> str:
        return format(value.quantize(Decimal("0.01"), ROUND_HALF_UP), "f")

    return {
        "currency": currency,
        "trades": len(shut),
        "open_trades": len(all_trades) - len(shut),
        "wins": len(wins),
        "losses": len([n for n in nets if n < ZERO]),
        "win_rate": None
        if not shut
        else format((Decimal(len(wins)) * HUNDRED / len(shut)).quantize(Decimal("0.1")), "f"),
        "profit": money(sum(nets, ZERO)),
        "gross_profit": money(sum((n for n in nets if n > ZERO), ZERO)),
        "gross_loss": money(sum((n for n in nets if n < ZERO), ZERO)),
        "largest_loss": money(min((n for n in nets if n < ZERO), default=ZERO)),
        "swap": money(sum((t.swap for t in shut), ZERO)),
        "commission": money(sum((t.commission for t in shut), ZERO)),
        "today_closed": money(closed_today),
        "today_floating": money(open_floating),
        "today": money(closed_today + open_floating),
        "items": [
            {
                "position_id": t.position_id,
                "side": t.side,
                "volume": clean.show(t.volume),
                "opened_at": datetime.fromtimestamp(t.opened_ms / 1000, UTC).isoformat(),
                "closed_at": None
                if t.closed_ms is None
                else datetime.fromtimestamp(t.closed_ms / 1000, UTC).isoformat(),
                "open_price": clean.show(t.open_price),
                "close_price": None if t.close_price is None else clean.show(t.close_price),
                "profit": money(t.profit),
                "swap": money(t.swap),
                "commission": money(t.commission),
                "net": money(t.net),
                "order_id": t.entry_order_id,
            }
            for t in reversed(all_trades)
        ],
    }


# ------------------------------------------------------------------ reading


def model_view(version: StrategyVersion | None) -> dict[str, Any] | None:
    """The built-in model a version runs, with its settings, for the chart; None for rules."""
    if version is None:
        return None
    model = StrategyDSL.model_validate(version.dsl_json).signal_model
    if model is None:
        return None
    return {
        "name": "trendline_breaker",
        "swing_length": model.swing_length,
        "retest_bars": model.retest_bars,
        "direction": model.direction,
        "stop_buffer_ticks": model.stop_buffer_ticks,
        "risk_reward": format(model.risk_reward.normalize(), "f"),
        "max_bars_in_trade": model.max_bars_in_trade,
        "entry_mode": model.entry_mode,
        "target_basis": model.target_basis,
    }


def to_public(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> dict[str, Any]:
    version = db.get(StrategyVersion, dep.strategy_version_id)
    strategy = None if version is None else db.get(Strategy, version.strategy_id)
    mine = owned(db, row, dep)
    closed, floating_now = today_result(db, row, dep, now)
    return {
        "id": dep.id,
        "connection_id": dep.connection_id,
        "label": dep.label,
        "strategy_id": None if strategy is None else strategy.id,
        "strategy_name": None if strategy is None else strategy.name,
        "strategy_version_id": dep.strategy_version_id,
        "strategy_version": None if version is None else version.version_int,
        "signal_model": model_view(version),
        "symbol": dep.symbol,
        "timeframe": dep.timeframe,
        "sizing": {"method": dep.sizing_method, "value": clean.show(dep.sizing_value)},
        "mode": dep.mode,
        "signal_source": dep.signal_source,
        "limits": {
            "max_open_positions": dep.max_open_positions,
            "max_trades_per_day": dep.max_trades_per_day,
            "daily_loss_limit": None
            if dep.daily_loss_limit is None
            else clean.show(dep.daily_loss_limit),
        },
        "on_stop": dep.on_stop,
        "status": dep.status,
        "status_note": dep.status_note,
        "bars_needed": dep.bars_needed,
        "last_bar_at": None if dep.last_bar_ts is None else as_utc(dep.last_bar_ts).isoformat(),
        "gap": None
        if dep.gap_from is None
        else {
            "from": as_utc(dep.gap_from).isoformat(),
            "to": None if dep.gap_to is None else as_utc(dep.gap_to).isoformat(),
        },
        "open_positions": [
            {
                "ticket": p["ticket"],
                "side": p["side"],
                "volume": p["volume"],
                "price_open": p["price_open"],
                "sl": p["sl"],
                "tp": p["tp"],
                "profit": p["profit"],
            }
            for p in mine.positions
        ],
        "pending_entries": mine.pending + mine.unseen,
        "today": format((closed + floating_now).quantize(Decimal("0.01"), ROUND_HALF_UP), "f"),
        "started_at": None if dep.started_at is None else as_utc(dep.started_at).isoformat(),
        "stopped_at": None if dep.stopped_at is None else as_utc(dep.stopped_at).isoformat(),
        "created_at": as_utc(dep.created_at).isoformat(),
    }


def list_public(db: Session, row: Mt5Connection, now: datetime) -> list[dict[str, Any]]:
    deps = db.scalars(
        select(Mt5Deployment)
        .where(Mt5Deployment.connection_id == row.id)
        .order_by(Mt5Deployment.created_at)
    )
    return [to_public(db, row, d, now) for d in deps]


def decision_public(d: Mt5Decision) -> dict[str, Any]:
    return {
        "id": d.id,
        "bar_time": as_utc(d.bar_ts).isoformat(),
        "received_at": as_utc(d.received_at).isoformat(),
        "outcome": d.outcome,
        "reason": d.reason,
        "values": d.values_json,
        "order_id": d.order_id,
        "approval_id": d.approval_id,
    }


def list_decisions(db: Session, dep: Mt5Deployment, *, limit: int, offset: int) -> dict[str, Any]:
    stmt = select(Mt5Decision).where(Mt5Decision.deployment_id == dep.id)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(stmt.order_by(Mt5Decision.bar_ts.desc()).limit(limit).offset(offset))
    return {"items": [decision_public(d) for d in rows], "total": total}


def list_events(db: Session, dep: Mt5Deployment, limit: int) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(Mt5BotEvent)
        .where(Mt5BotEvent.deployment_id == dep.id)
        .order_by(Mt5BotEvent.at.desc())
        .limit(limit)
    )
    return [
        {"at": as_utc(e.at).isoformat(), "kind": e.kind, "text": e.text, "order_id": e.order_id}
        for e in rows
    ]


def list_orders(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, *, limit: int, offset: int
) -> dict[str, Any]:
    stmt = select(Mt5Order).where(Mt5Order.source == source_of(dep))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    found = list(db.scalars(stmt.order_by(Mt5Order.created_at.desc()).limit(limit).offset(offset)))
    return {"items": order_flow.public_many(db, row, found), "total": total}


def approval_public(a: Mt5Approval, dep: Mt5Deployment, now: datetime) -> dict[str, Any]:
    left = int((as_utc(a.expires_at) - now).total_seconds() * 1000)
    return {
        "id": a.id,
        "connection_id": a.connection_id,
        "deployment_id": a.deployment_id,
        "label": dep.label,
        "symbol": dep.symbol,
        "timeframe": dep.timeframe,
        "action": a.action,
        "plan": a.plan_json,
        "status": a.status,
        "created_at": as_utc(a.created_at).isoformat(),
        "expires_at": as_utc(a.expires_at).isoformat(),
        "expires_in_ms": max(0, left) if a.status == "waiting" else 0,
        "order_id": a.order_id,
    }
