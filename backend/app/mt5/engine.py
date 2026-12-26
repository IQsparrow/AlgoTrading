"""The bot engine: one decision per closed bar, entries and exits through the order function
(docs/29 section 13).

Rules run on CLOSED bars only and never across a gap. A bar is acted on only if it arrives soon
after its close; a late bar is recorded and nothing is sent. Every order, an entry with its stop
loss and target or an exit, goes through `orders.place` with the source "bot:<deployment id>", so
it meets every check of docs/29 section 12 and the account-wide limits and kill switch. In approval
mode the order is made only when the owner approves, and then goes through the same checks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.backtest.simulator import atr_indicator_id, time_exit_due
from app.core.errors import NotFoundError, ValidationError
from app.core.time import as_utc
from app.db.models import (
    Mt5Approval,
    Mt5BotEvent,
    Mt5Connection,
    Mt5Deal,
    Mt5Decision,
    Mt5Deployment,
    Mt5HistoryRequest,
    Mt5Order,
    Mt5Symbol,
    StrategyVersion,
    User,
)
from app.fx.backtest import in_market_sessions
from app.mt5 import account_data, bars, bots, clean, history, signals, tlb_bot
from app.mt5 import orders as order_flow
from app.strategies import engine as rules
from app.strategies.dsl import StrategyDSL

log = logging.getLogger(__name__)

GAP_RETRY_AFTER = timedelta(seconds=30)
CLOSE_GRACE = timedelta(seconds=1)  # the position list must be this much newer than the fill
FOLLOW_STOPPED = timedelta(minutes=15)  # how long a stopped bot follows a late entry
DEALS_WAIT = timedelta(minutes=2)  # how long a vanished position waits for its closing deal
HALTED = ("paused", "stopped", "error")  # a bot that is not managing the orders it left
CANCEL_AGAIN_AFTER = timedelta(seconds=30)  # before a refused cancel of a resting order is retried
_VANISHED: dict[str, datetime] = {}  # order id -> when its position was first seen missing


@dataclass
class Outcome:
    outcome: str
    reason: str
    order_id: str | None = None
    approval_id: str | None = None
    acted: str | None = None  # the outside-signal action this outcome answered, if any


def _dsl(db: Session, dep: Mt5Deployment) -> StrategyDSL:
    version = db.get(StrategyVersion, dep.strategy_version_id)
    assert version is not None
    return StrategyDSL.model_validate(version.dsl_json)


def _symbol(db: Session, row: Mt5Connection, name: str) -> Mt5Symbol | None:
    return db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == name)
    )


def _event(
    db: Session,
    dep: Mt5Deployment,
    kind: str,
    text: str,
    now: datetime,
    order_id: str | None = None,
) -> None:
    db.add(Mt5BotEvent(deployment_id=dep.id, at=now, kind=kind, text=text[:200], order_id=order_id))


# ------------------------------------------------------------------ live bars


def receive_live_bars(
    db: Session,
    row: Mt5Connection,
    *,
    symbol: str,
    timeframe: str,
    raw: list[Any],
    now: datetime,
) -> dict[str, int]:
    """Store the closed bars the bridge sends and let every running bot on the series decide."""
    name = clean.symbol_name(symbol, "symbol")
    sym = _symbol(db, row, name)
    if sym is None:
        raise ValidationError("symbol does not exist or is not active on this connection")
    checked = bars.check_live(sym, timeframe, raw, now, row.server_utc_offset_seconds)
    stored = duplicates = 0
    for bar in checked:
        at = datetime.fromtimestamp(bar.time, UTC)
        previous = bars.previous_bar(db, row, name, timeframe, at)
        if bars.store(db, row, name, timeframe, bar):
            stored += 1
        else:
            duplicates += 1
        gap = bars.is_gap(sym, timeframe, previous, at)
        running = list(
            db.scalars(
                select(Mt5Deployment).where(
                    Mt5Deployment.connection_id == row.id,
                    Mt5Deployment.symbol == name,
                    Mt5Deployment.timeframe == timeframe,
                    Mt5Deployment.status == "running",
                )
            )
        )
        for dep in running:
            _on_bar(db, row, dep, sym, at, previous if gap else None, now)
    return {"stored": stored, "duplicates": duplicates}


def _claim(db: Session, dep: Mt5Deployment, at: datetime, now: datetime) -> Mt5Decision | None:
    """The unique key (deployment, bar) is what makes a bar count once: a repeat, or a restart,
    finds the row and does nothing."""
    decision = Mt5Decision(
        deployment_id=dep.id,
        bar_ts=at,
        received_at=now,
        outcome="evaluating",
        reason="",
        values_json={},
    )
    db.add(decision)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    return decision


def _on_bar(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    sym: Mt5Symbol,
    at: datetime,
    gap_after: datetime | None,
    now: datetime,
) -> None:
    db.refresh(dep)
    if dep.status != "running":
        return
    decision = _claim(db, dep, at, now)
    if decision is None:
        return
    db.refresh(dep)
    db.refresh(row)
    db.info["mt5_decision"] = decision.id  # an approval made now belongs to this decision
    try:
        result, values = _decide(db, row, dep, sym, at, gap_after, now)
    except Exception as exc:  # a bad bar must not stop the bridge's call; the row shows why
        log.exception("bot %s failed on a bar", dep.id)
        result, values = Outcome("error", f"{type(exc).__name__}: {exc}"[:200]), {}
    finally:
        db.info.pop("mt5_decision", None)
    decision.outcome = result.outcome
    decision.reason = result.reason[:200]
    decision.values_json = values
    decision.order_id = result.order_id
    decision.approval_id = result.approval_id
    dep.last_bar_ts = at
    db.commit()


def _shown(values: rules.Values, i: int) -> dict[str, Any]:
    out: dict[str, Any] = {"close": clean.show(values["price"]["close"][i] or Decimal(0))}
    for key, columns in values.items():
        if key == "price":
            continue
        for column, series in columns.items():
            value = series[i]
            out[key if column == "value" else f"{key}.{column}"] = (
                None if value is None else clean.show(value)
            )
    return out


def _decide(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    sym: Mt5Symbol,
    at: datetime,
    gap_after: datetime | None,
    now: datetime,
) -> tuple[Outcome, dict[str, Any]]:
    """One bar's decision. For an outside-signal bot (D155) the requests that arrived in this bar
    are read first and each is settled with what the bar decided, so none is left to act later."""
    asked = signals.take(db, dep, at, now) if signals.is_external(dep) else None
    decision_id = db.info.get("mt5_decision")
    try:
        result, values = _decide_bar(db, row, dep, sym, at, gap_after, now, asked)
    except Exception:
        if asked:  # a bar that failed answers its requests with "not taken", never later
            signals.settle(
                asked, acted=None, detail="the bar failed", decision_id=decision_id, now=now
            )
        raise
    if asked:
        signals.settle(
            asked, acted=result.acted, detail=result.reason, decision_id=decision_id, now=now
        )
    return result, values


def _decide_bar(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    sym: Mt5Symbol,
    at: datetime,
    gap_after: datetime | None,
    now: datetime,
    asked: signals.Asked | None,
) -> tuple[Outcome, dict[str, Any]]:
    seconds = history.TIMEFRAMES[dep.timeframe][1]
    step = timedelta(seconds=seconds)
    if gap_after is not None and dep.gap_from is None:
        dep.gap_from, dep.gap_to = gap_after + step, at
        dep.gap_request_id = None
        _event(db, dep, "gap", f"bars missing from {dep.gap_from.isoformat()}; entries paused", now)
        _request_gap(db, row, dep, now)
    if dep.gap_from is not None:
        return Outcome("gap", "no action: bars are missing; waiting for history to fill them"), {}
    lateness = now - (at + step)
    window = bots.late_window(dep.timeframe)
    if lateness > window:
        return Outcome(
            "late",
            f"late, no action: the bar arrived {int(lateness.total_seconds())} s after its close "
            f"(the window is {int(window.total_seconds())} s)",
        ), {}
    dsl = _dsl(db, dep)
    candles = bars.window(db, row, sym, dep.timeframe, at, dep.bars_needed)
    if len(candles) < dep.bars_needed or as_utc(candles[-1].ts_utc) != at:
        return Outcome(
            "no_data",
            f"no action: {len(candles)} stored bars, {dep.bars_needed} needed up to this bar",
        ), {}
    if dsl.signal_model is not None:
        return _decide_model(db, row, dep, dsl, sym, candles, at, step, now)
    series = [
        rules.Bar(as_utc(c.ts_utc), c.open, c.high, c.low, c.close, c.volume) for c in candles
    ]
    values = rules.prepare(dsl, series)
    i = len(series) - 1
    flags = {
        "long_entry": rules.entry_allowed(dsl, series, values, i),
        "short_entry": rules.short_entry_allowed(dsl, series, values, i),
        "long_exit": rules.exit_met(dsl, values, i),
        "short_exit": rules.short_exit_met(dsl, values, i),
    }
    if asked is not None:
        # An outside-signal bot never enters on the strategy's own entry rules: a request asks,
        # or nothing does. Its exit rules, exit time, stop and target stay the strategy's.
        flags["long_entry"] = asked.wants(signals.ENTER_LONG)
        flags["short_entry"] = asked.wants(signals.ENTER_SHORT)
    exit_asked = asked is not None and asked.wants(signals.EXIT)
    shown = {**_shown(values, i), "rules": flags}
    if asked:
        shown["signals"] = sorted({s.action for s in asked.signals})
    atr_id = atr_indicator_id(dsl)
    atr = None if atr_id is None else values[atr_id]["value"][i]
    next_open = at + step
    time_exit = time_exit_due(dsl, next_open)
    mine = bots.owned(db, row, dep)

    exits = [
        p
        for p in mine.positions
        if time_exit or exit_asked or flags["long_exit" if p["side"] == "buy" else "short_exit"]
    ]
    if exits:
        why = "time exit" if time_exit else "exit signal" if exit_asked else "exit rules satisfied"
        result = _exit(db, row, dep, exits, why, now)
        result.acted = signals.EXIT if exit_asked else None
        return result, shown

    if not flags["long_entry"] and not flags["short_entry"]:
        if exit_asked:
            return Outcome("none", "exit signal, but the bot holds no position"), shown
        return Outcome("none", "no entry or exit signal"), shown
    if flags["long_entry"] and flags["short_entry"]:
        return Outcome("none", "long and short entry both hold; no entry is taken"), shown
    side = "buy" if flags["long_entry"] else "sell"
    blocked = _entry_block(db, row, dep, dsl, mine, at, time_exit, now)
    if blocked is None and asked is not None and not signals.enabled():
        blocked = signals.SWITCH_OFF
    if blocked is not None:
        return Outcome("blocked", f"{side} signal, not taken: {blocked}"), shown
    if not in_market_sessions(dsl, at):
        return Outcome(
            "blocked", f"{side} signal, not taken: outside the strategy's sessions"
        ), shown
    kind = "enter_long" if side == "buy" else "enter_short"
    acted = None if asked is None else signals.ENTER_LONG if side == "buy" else signals.ENTER_SHORT
    plan = {"side": side, "atr": None if atr is None else clean.show(atr), "bar": at.isoformat()}
    if dep.mode == "approval":
        approval = _ask(db, row, dep, "enter", plan, now)
        what = "entry rules satisfied" if asked is None else "entry signal"
        return Outcome(
            kind, f"{what}; waiting for approval", approval_id=approval.id, acted=acted
        ), shown
    order, text = _place_entry(db, row, dep, dsl, sym, side, atr, now)
    return Outcome(kind, text, order_id=None if order is None else order.id, acted=acted), shown


MODEL_ENTER = {"buy": "enter_long", "sell": "enter_short"}


def _bars_in_trade(position: dict[str, Any], at: datetime, step: timedelta, mode: str) -> int:
    """Bars from the one the position opened in to the bar that just closed (`at` is its open)."""
    seconds = int(step.total_seconds())
    opened = int(position["time_msc"]) // 1000
    bar = opened - opened % seconds
    first = bar - seconds if mode == "close" else bar  # a market entry fills just after a close
    return (int(at.timestamp()) - first) // seconds


def _decide_model(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    sym: Mt5Symbol,
    candles: list[Any],
    at: datetime,
    step: timedelta,
    now: datetime,
) -> tuple[Outcome, dict[str, Any]]:
    """A built-in signal model decides (docs/29 section 14.7). Stops and targets come from the
    model; a time exit is a close order; everything else is the same as for rules."""
    model = dsl.signal_model
    assert model is not None
    analysis = tlb_bot.analyze(model, sym, candles, step)
    shown = analysis.shown
    mine = bots.owned(db, row, dep)
    if model.max_bars_in_trade > 0:
        due = [
            p
            for p in mine.positions
            if _bars_in_trade(p, at, step, model.entry_mode) >= model.max_bars_in_trade - 1
        ]
        if due:
            return _exit(db, row, dep, due, "time exit", now), shown
    if model.entry_mode == "limit_at_line":
        return _manage_limits(db, row, dep, dsl, sym, analysis, mine, at, now), shown
    if not analysis.entries:
        return Outcome("none", "no signal on this bar"), shown
    entry = analysis.entries[0]
    kind = MODEL_ENTER[entry.side]
    blocked = _entry_block(db, row, dep, dsl, mine, at, False, now)
    if blocked is not None:
        return Outcome("blocked", f"{entry.side} signal, not taken: {blocked}"), shown
    plan = {
        "model": "tlb",
        "kind": "market",
        "side": entry.side,
        "line": clean.show(entry.line),
        "stop": clean.show(entry.stop),
        "line_target": clean.show(entry.line_target),
        "bar": at.isoformat(),
    }
    if dep.mode == "approval":
        approval = _ask(db, row, dep, "enter", plan, now)
        return Outcome(kind, "retest signal; waiting for approval", approval_id=approval.id), shown
    order, text = _place_model_entry(db, row, dep, dsl, sym, plan, now)
    return Outcome(kind, text, order_id=None if order is None else order.id), shown


def _place_model_entry(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    sym: Mt5Symbol,
    plan: dict[str, Any],
    now: datetime,
) -> tuple[Mt5Order | None, str]:
    """The order a model signal asks for: a market order with the model's stop, or a limit order."""
    model = dsl.signal_model
    assert model is not None
    side = plan["side"]
    balance = Decimal((row.account_json or {})["balance"])
    if plan["kind"] == "limit":
        price, sl, tp = Decimal(plan["price"]), Decimal(plan["stop"]), Decimal(plan["target"])
        lots = bots.lots_for(dep, dsl, sym, balance, abs(price - sl))
        if isinstance(lots, str):
            return None, f"no order: {lots}"
        order = order_flow.place(
            db,
            row,
            order_flow.OrderRequest(
                action="limit", symbol=dep.symbol, side=side, volume=lots, price=price, sl=sl, tp=tp
            ),
            now,
            bots.source_of(dep),
        )
        if order.status == "rejected":
            return order, f"limit order refused: {order.reason}"
        return order, f"limit {side} {clean.show(lots)} lots at {clean.show(price)}"
    quote = (row.quotes_json or {}).get(dep.symbol)
    if quote is None:
        return None, "no order: no price has been reported for the symbol"
    ref = Decimal(quote["ask"] if side == "buy" else quote["bid"])
    entry = tlb_bot.Entry(
        side, Decimal(plan["line"]), Decimal(plan["stop"]), Decimal(plan["line_target"])
    )
    found = tlb_bot.market_levels(model, entry, ref, sym)
    if isinstance(found, str):
        return None, f"no order: {found}"
    sl, tp, distance = found
    lots = bots.lots_for(dep, dsl, sym, balance, distance)
    if isinstance(lots, str):
        return None, f"no order: {lots}"
    return _send_market(db, row, dep, side, lots, sl, tp, now)


def _resting(
    db: Session, row: Mt5Connection, dep: Mt5Deployment
) -> dict[str, tuple[Mt5Order, dict[str, Any]]]:
    """The bot's limit orders waiting at the broker, by side."""
    out: dict[str, tuple[Mt5Order, dict[str, Any]]] = {}
    for order in bots.entry_orders(db, dep):
        if order.action != "limit" or order.status != "done" or order.side is None:
            continue
        waiting = next((p for p in (row.orders_json or []) if order.tag in p["comment"]), None)
        if waiting is not None:
            out[order.side] = (order, waiting)
    return out


def _manage_limits(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    sym: Mt5Symbol,
    analysis: tlb_bot.Analysis,
    mine: bots.Owned,
    at: datetime,
    now: datetime,
) -> Outcome:
    """ "limit_at_line": after a break a limit order rests at the line, moved when the line's price
    changes, and cancelled when the line is dropped, used or replaced, the window ends or the
    signal is rejected. A new limit order waits for approval in approval mode; moving or
    cancelling one the bot already has does not."""
    source = bots.source_of(dep)
    resting = _resting(db, row, dep)
    flying = {
        o.side
        for o in bots.entry_orders(db, dep)
        if o.action == "limit" and o.status in order_flow.IN_FLIGHT
    }
    notes: list[str] = []
    kind = "none"
    first_order: str | None = None
    approval_id: str | None = None
    for side in ("buy", "sell"):
        want = analysis.limits.get(side)
        have = resting.get(side)
        if have is not None and row.risk_kill_switch:
            notes.append(
                f"{side} limit left as it is: the kill switch is on, it is being cancelled"
            )
            continue
        if have is not None:
            order, waiting = have
            ticket = waiting["ticket"]
            if want is None:
                placed = order_flow.place(
                    db,
                    row,
                    order_flow.OrderRequest(action="cancel_order", order_ticket=ticket),
                    now,
                    source,
                )
                notes.append(f"{side} limit cancelled ({placed.status})")
            elif (Decimal(waiting["price"]), Decimal(waiting["sl"]), Decimal(waiting["tp"])) != (
                want.price,
                want.stop,
                want.target,
            ):
                placed = order_flow.place(
                    db,
                    row,
                    order_flow.OrderRequest(
                        action="modify_order",
                        order_ticket=ticket,
                        price=want.price,
                        sl=want.stop,
                        tp=want.target,
                    ),
                    now,
                    source,
                )
                notes.append(f"{side} limit moved to {clean.show(want.price)} ({placed.status})")
            continue
        if want is None or side in flying:
            continue
        blocked = _entry_block(db, row, dep, dsl, mine, at, False, now)
        if blocked is not None:
            notes.append(f"{side} limit not placed: {blocked}")
            continue
        plan = {
            "model": "tlb",
            "kind": "limit",
            "side": side,
            "price": clean.show(want.price),
            "stop": clean.show(want.stop),
            "target": clean.show(want.target),
            "bar": at.isoformat(),
        }
        kind = MODEL_ENTER[side]
        if dep.mode == "approval":
            approval_id = approval_id or _ask(db, row, dep, "enter", plan, now).id
            notes.append(f"{side} limit at {clean.show(want.price)}: waiting for approval")
        else:
            made, text = _place_model_entry(db, row, dep, dsl, sym, plan, now)
            first_order = first_order or (None if made is None else made.id)
            notes.append(text)
    return Outcome(
        kind, "; ".join(notes) or "no limit order to place or change", first_order, approval_id
    )


def _entry_block(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    mine: bots.Owned,
    at: datetime,
    time_exit: bool,
    now: datetime,
) -> str | None:
    """Why a signal is not taken: the kill switch, the exit time, or one of the bot's own limits.
    The account-wide limits are checked by the order function itself."""
    if row.risk_kill_switch:
        return "the kill switch is on"
    if time_exit:
        return "past the strategy's exit time"
    if mine.count >= dep.max_open_positions:
        return f"the bot already holds {mine.count} of {dep.max_open_positions} positions"
    if dep.max_trades_per_day is not None:
        done = bots.trades_today(db, dep, now)
        if done >= dep.max_trades_per_day:
            return f"{done} trades today; the limit is {dep.max_trades_per_day}"
    limits = [x for x in (dep.daily_loss_limit, dsl.risk.max_daily_loss) if x is not None]
    if limits and _awaiting_close(db, row, dep):
        return "waiting for the closing result of a position before the daily loss is known"
    if limits:
        closed, floating = bots.today_result(db, row, dep, now)
        if closed + floating <= -min(limits):
            return f"the bot's daily loss limit of {clean.show(min(limits))} is reached"
    return None


def _awaiting_close(db: Session, row: Mt5Connection, dep: Mt5Deployment) -> bool:
    """A position of the bot has left the terminal's list and its closing deal has not arrived
    (and has not been given up on): its loss is not known yet, so it must not count as zero."""
    if row.snapshot_at is None:
        return False
    seen = as_utc(row.snapshot_at)
    positions = list(row.positions_json or [])
    recorded = set(
        db.scalars(
            select(Mt5BotEvent.order_id).where(
                Mt5BotEvent.deployment_id == dep.id, Mt5BotEvent.kind == "closed"
            )
        )
    )
    closed = {t.entry_order_id for t in bots.trades(db, row, dep) if t.closed_ms is not None}
    for entry in bots.entry_orders(db, dep):
        if entry.status != "done" or entry.finished_at is None or entry.id in recorded:
            continue
        if entry.id in closed or any(entry.tag in p["comment"] for p in positions):
            continue
        if seen <= as_utc(entry.finished_at) + CLOSE_GRACE:
            continue  # the position list may simply not show the fill yet
        if entry.action == "limit" and not db.scalar(
            select(Mt5Deal.id).where(
                Mt5Deal.connection_id == row.id,
                Mt5Deal.entry == "in",
                Mt5Deal.comment.contains(entry.tag),
            )
        ):
            continue  # a limit order that never filled has nothing to wait for
        return True
    return False


# ------------------------------------------------------------------ sending orders


def _place_entry(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    dsl: StrategyDSL,
    sym: Mt5Symbol,
    side: str,
    atr: Decimal | None,
    now: datetime,
) -> tuple[Mt5Order | None, str]:
    quote = (row.quotes_json or {}).get(dep.symbol)
    if quote is None:
        return None, "no order: no price has been reported for the symbol"
    ref = Decimal(quote["ask"] if side == "buy" else quote["bid"])
    found = bots.levels(dsl, side, ref, atr, sym)
    if isinstance(found, str):
        return None, f"no order: {found}"
    balance = Decimal((row.account_json or {})["balance"])
    lots = bots.lots_for(dep, dsl, sym, balance, found.stop_distance)
    if isinstance(lots, str):
        return None, f"no order: {lots}"
    return _send_market(db, row, dep, side, lots, found.sl, found.tp, now)


def _send_market(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    side: str,
    lots: Decimal,
    sl: Decimal,
    tp: Decimal | None,
    now: datetime,
) -> tuple[Mt5Order, str]:
    order = order_flow.place(
        db,
        row,
        order_flow.OrderRequest(
            action="market", symbol=dep.symbol, side=side, volume=lots, sl=sl, tp=tp
        ),
        now,
        bots.source_of(dep),
    )
    if order.status == "rejected":
        return order, f"order refused: {order.reason}"
    return order, f"order {order.status}: {clean.show(lots)} lots {side}"


def _exit(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    positions: list[dict[str, Any]],
    why: str,
    now: datetime,
) -> Outcome:
    waiting = {
        a.plan_json.get("position_ticket")
        for a in db.scalars(
            select(Mt5Approval).where(
                Mt5Approval.deployment_id == dep.id,
                Mt5Approval.status == "waiting",
                Mt5Approval.action == "exit",
            )
        )
    }
    first_order: str | None = None
    first_approval: str | None = None
    notes: list[str] = []
    for position in positions:
        ticket = position["ticket"]
        if ticket in waiting:
            notes.append(f"position {ticket}: still waiting for approval")
            continue
        if dep.mode == "approval":
            approval = _ask(db, row, dep, "exit", {"position_ticket": ticket, "why": why}, now)
            first_approval = first_approval or approval.id
            notes.append(f"position {ticket}: waiting for approval")
            continue
        order = _place_close(db, row, dep, ticket, now)
        first_order = first_order or order.id
        notes.append(f"position {ticket}: close {order.status}")
    return Outcome("exit", f"{why}; " + "; ".join(notes), first_order, first_approval)


def _place_close(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, ticket: int, now: datetime
) -> Mt5Order:
    return order_flow.place(
        db,
        row,
        order_flow.OrderRequest(action="close_position", position_ticket=ticket),
        now,
        bots.source_of(dep),
    )


# ------------------------------------------------------------------ approvals


def _ask(
    db: Session,
    row: Mt5Connection,
    dep: Mt5Deployment,
    action: str,
    plan: dict[str, Any],
    now: datetime,
) -> Mt5Approval:
    approval = Mt5Approval(
        connection_id=row.id,
        deployment_id=dep.id,
        decision_id="",
        action=action,
        plan_json=plan,
        status="waiting",
        created_at=now,
        expires_at=now + bots.APPROVAL_TTL,
    )
    approval.decision_id = db.info.get("mt5_decision", "")  # the decision being made, by its id
    db.add(approval)
    db.flush()
    return approval


def _find_approval(db: Session, user: User, approval_id: str) -> tuple[Mt5Approval, Mt5Connection]:
    approval = db.get(Mt5Approval, approval_id)
    row = None if approval is None else db.get(Mt5Connection, approval.connection_id)
    if approval is None or row is None or row.user_id != user.id:
        raise NotFoundError("approval request not found", details={"id": approval_id})
    return approval, row


def _expire_approvals(db: Session, row: Mt5Connection, now: datetime) -> None:
    for a in db.scalars(
        select(Mt5Approval).where(
            Mt5Approval.connection_id == row.id,
            Mt5Approval.status == "waiting",
            Mt5Approval.expires_at <= now,
        )
    ):
        a.status = "expired"
        a.decided_at = now
        dep = db.get(Mt5Deployment, a.deployment_id)
        if dep is not None:
            _event(
                db,
                dep,
                "approval_expired",
                f"the {a.action} was not approved in time; dropped",
                now,
            )


def list_waiting(db: Session, user: User, now: datetime) -> list[dict[str, Any]]:
    found = db.execute(
        select(Mt5Approval, Mt5Deployment)
        .join(Mt5Deployment, Mt5Deployment.id == Mt5Approval.deployment_id)
        .join(Mt5Connection, Mt5Connection.id == Mt5Approval.connection_id)
        .where(
            Mt5Connection.user_id == user.id,
            Mt5Approval.status == "waiting",
            Mt5Approval.expires_at > now,
        )
        .order_by(Mt5Approval.created_at)
    )
    return [bots.approval_public(a, d, now) for a, d in found]


def approve(db: Session, user: User, approval_id: str, now: datetime) -> dict[str, Any]:
    """Make the waiting order now. It goes through every check, with the price of this moment."""
    approval, row = _find_approval(db, user, approval_id)
    dep = db.get(Mt5Deployment, approval.deployment_id)
    assert dep is not None
    if approval.status == "waiting" and as_utc(approval.expires_at) <= now:
        approval.status, approval.decided_at = "expired", now
        db.commit()
    if approval.status != "waiting":
        raise bots.BotConflict(f"this request is {approval.status}")
    if dep.status != "running":
        raise bots.BotConflict(f"the bot is {dep.status}; start it to approve its orders")
    claimed = db.execute(
        update(Mt5Approval)
        .where(Mt5Approval.id == approval.id, Mt5Approval.status == "waiting")
        .values(status="approved", decided_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        db.rollback()
        raise bots.BotConflict("this request was decided a moment ago")
    db.commit()
    db.refresh(approval)
    db.refresh(dep)
    db.refresh(row)
    order: Mt5Order | None = None
    refusal = _approval_refusal(db, row, dep, approval, now)
    if refusal is not None:
        # The status and the limits may have changed since the request was made: the claim is
        # used up, nothing is placed, and the reason is recorded.
        approval.status = "refused"
        text = f"not placed: {refusal}"
    else:
        try:
            order, text = _place_approved(db, row, dep, approval, now)
        except Exception as exc:  # the claim is used up: refuse cleanly and say why
            log.exception("bot %s could not place an approved order", dep.id)
            db.rollback()
            approval = db.get(Mt5Approval, approval.id) or approval
            dep = db.get(Mt5Deployment, dep.id) or dep
            order, text = None, f"not placed: {type(exc).__name__}: {exc}"[:190]
            approval.status = "refused"
    approval.order_id = None if order is None else order.id
    decision = db.get(Mt5Decision, approval.decision_id) if approval.decision_id else None
    if decision is not None and order is not None:
        decision.order_id = order.id
    kind = "approved" if refusal is None and order is not None else "approval_refused"
    _event(db, dep, kind, f"approved: {text}"[:200], now, None if order is None else order.id)
    db.commit()
    return {
        "approval": bots.approval_public(approval, dep, now),
        "order": None if order is None else order_flow.public_many(db, row, [order])[0],
        "note": text,
    }


def _approval_refusal(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, approval: Mt5Approval, now: datetime
) -> str | None:
    """Re-check, after the claim and just before the order is made: the bot still runs, and for an
    entry the bot's own limits (trades per day, daily loss, exit time, open positions) still
    allow it. The account-wide checks are run by the order function itself."""
    if dep.status != "running":
        return f"the bot is {dep.status}"
    if approval.action != "enter":
        return None
    plan = approval.plan_json
    at = as_utc(datetime.fromisoformat(plan["bar"]))
    dsl = _dsl(db, dep)
    step = timedelta(seconds=history.TIMEFRAMES[dep.timeframe][1])
    time_exit = dsl.signal_model is None and time_exit_due(dsl, at + step)
    return _entry_block(db, row, dep, dsl, bots.owned(db, row, dep), at, time_exit, now)


def _place_approved(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, approval: Mt5Approval, now: datetime
) -> tuple[Mt5Order | None, str]:
    if approval.action == "exit":
        ticket = approval.plan_json["position_ticket"]
        if not any(p["ticket"] == ticket for p in bots.owned(db, row, dep).positions):
            return None, f"position {ticket} is no longer open"
        order = _place_close(db, row, dep, ticket, now)
        return order, f"close {order.status}"
    sym = _symbol(db, row, dep.symbol)
    if sym is None:
        return None, f"{dep.symbol} is not a symbol of this connection any more"
    plan = approval.plan_json
    if plan.get("model") == "tlb":
        return _place_model_entry(db, row, dep, _dsl(db, dep), sym, plan, now)
    atr = None if plan.get("atr") is None else Decimal(plan["atr"])
    return _place_entry(db, row, dep, _dsl(db, dep), sym, plan["side"], atr, now)


def reject(db: Session, user: User, approval_id: str, now: datetime) -> dict[str, Any]:
    approval, _row = _find_approval(db, user, approval_id)
    dep = db.get(Mt5Deployment, approval.deployment_id)
    assert dep is not None
    claimed = db.execute(
        update(Mt5Approval)
        .where(Mt5Approval.id == approval.id, Mt5Approval.status == "waiting")
        .values(status="rejected", decided_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        db.rollback()
        raise bots.BotConflict(f"this request is {approval.status}")
    _event(db, dep, "rejected", f"the {approval.action} was rejected by the owner", now)
    db.commit()
    db.refresh(approval)
    return {"approval": bots.approval_public(approval, dep, now)}


# ------------------------------------------------------------------ on each check-in


def tick(db: Session, row: Mt5Connection, now: datetime) -> None:
    """Housekeeping on every check-in: waiting approvals past 60 seconds are dropped, a starting
    bot waits for its history, a gap waits for its fill, and a position that is gone from the
    terminal's list is recorded with its result."""
    deps = list(db.scalars(select(Mt5Deployment).where(Mt5Deployment.connection_id == row.id)))
    if not deps:
        return
    _expire_approvals(db, row, now)
    for dep in deps:
        if dep.status == "starting":
            _warm_up(db, row, dep, now)
        if dep.status in ("running", "paused") and dep.gap_from is not None:
            _mend_gap(db, row, dep, now)
        _reconcile(db, row, dep, now)
        _follow_stopped(db, row, dep, now)
    db.commit()


def enforce_halts(db: Session, row: Mt5Connection, now: datetime) -> None:
    """At every check-in: a resting order this app placed is cancelled while the kill switch is on,
    or once the bot that placed it is paused, stopped, failed or deleted. It is done here and not
    at the button, so that an order still on its way at that moment is caught when it appears, and
    a terminal that was silent is dealt with when it returns (D152)."""
    resting = order_flow.app_resting(db, row)
    if not resting or not order_flow.gates_open(db, row, now):
        return
    for pending, origin in resting:
        dep = None
        if origin.source.startswith(order_flow.BOT_SOURCE):
            dep = db.get(Mt5Deployment, origin.source[len(order_flow.BOT_SOURCE) :])
            if not row.risk_kill_switch and dep is not None and dep.status not in HALTED:
                continue
        elif not row.risk_kill_switch:
            continue
        ticket = pending["ticket"]
        asked = db.scalar(
            select(Mt5Order.id).where(
                Mt5Order.connection_id == row.id,
                Mt5Order.action == "cancel_order",
                Mt5Order.order_ticket == ticket,
                or_(
                    Mt5Order.status.in_(order_flow.IN_FLIGHT),
                    Mt5Order.created_at > now - CANCEL_AGAIN_AFTER,
                ),
            )
        )
        if asked is not None:
            continue
        placed = order_flow.cancel_order(db, row, ticket, now)
        if dep is not None:
            _event(
                db,
                dep,
                "resting_cancelled",
                f"resting order {ticket}: cancel {placed.status}",
                now,
                placed.id,
            )
            db.commit()


def _follow_stopped(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> None:
    """A bot stopped with "close positions" may still have an entry on its way to the terminal.
    For a while after the stop, a position that entry opens is closed as soon as it shows."""
    if dep.status != "stopped" or dep.on_stop != "close" or dep.stopped_at is None:
        return
    if now - as_utc(dep.stopped_at) > FOLLOW_STOPPED:
        return
    source = bots.source_of(dep)
    for position in bots.owned(db, row, dep).positions:
        recent = db.scalar(
            select(Mt5Order.id).where(
                Mt5Order.source == source,
                Mt5Order.action == "close_position",
                Mt5Order.position_ticket == position["ticket"],
                Mt5Order.created_at > now - timedelta(seconds=5),
            )
        )
        if recent is not None:
            continue
        placed = _place_close(db, row, dep, position["ticket"], now)
        _event(
            db,
            dep,
            "close_after_stop",
            f"position {position['ticket']} opened after the stop; closing it ({placed.status})",
            now,
            placed.id,
        )


def _warm_up(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> None:
    request = (
        None if dep.warmup_request_id is None else db.get(Mt5HistoryRequest, dep.warmup_request_id)
    )
    if request is None or request.status in ("queued", "running"):
        if request is None:
            dep.status, dep.status_note = "error", "the history request for the start was lost"
        return
    if request.status != "done":
        dep.status, dep.status_note = (
            "error",
            f"history did not load: {request.error or request.status}"[:200],
        )
        _event(db, dep, "error", dep.status_note, now)
        return
    sym = _symbol(db, row, dep.symbol)
    have = 0 if sym is None else len(bars.window(db, row, sym, dep.timeframe, now, dep.bars_needed))
    if have < dep.bars_needed:
        dep.status = "error"
        dep.status_note = f"not enough history: {have} bars stored, {dep.bars_needed} needed"
        _event(db, dep, "error", dep.status_note, now)
        return
    dep.status, dep.status_note = "running", ""
    _event(db, dep, "running", f"history loaded ({have} bars); the bot is running", now)


def _request_gap(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> None:
    assert dep.gap_from is not None and dep.gap_to is not None
    try:
        request = history.create_request(
            db,
            row,
            symbol=dep.symbol,
            timeframe=dep.timeframe,
            start=dep.gap_from,
            end=dep.gap_to,
            now=now,
        )
    except history.HistoryBusy:
        return  # the next check-in tries again
    dep.gap_request_id = request.id


def _mend_gap(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> None:
    request = None if dep.gap_request_id is None else db.get(Mt5HistoryRequest, dep.gap_request_id)
    if request is None:
        _request_gap(db, row, dep, now)
    elif request.status == "done":
        _event(db, dep, "gap_filled", "the missing bars were loaded; entries resume", now)
        dep.gap_from = dep.gap_to = None
        dep.gap_request_id = None
    elif (
        request.status in ("failed", "expired")
        and now - as_utc(request.updated_at) >= GAP_RETRY_AFTER
    ):
        _request_gap(db, row, dep, now)


def _reconcile(db: Session, row: Mt5Connection, dep: Mt5Deployment, now: datetime) -> None:
    """A position that was open and is no longer in the terminal's list was closed, by the bot's
    exit order or at the broker (its stop or target). It is recorded once, with its result."""
    if row.snapshot_at is None:
        return
    seen = as_utc(row.snapshot_at)
    positions = list(row.positions_json or [])
    recorded = set(
        db.scalars(
            select(Mt5BotEvent.order_id).where(
                Mt5BotEvent.deployment_id == dep.id, Mt5BotEvent.kind == "closed"
            )
        )
    )
    in_step = row.deals_total is None or row.deals_total == account_data.stored_deals(db, row)
    for entry in bots.entry_orders(db, dep):
        if entry.status != "done" or entry.finished_at is None or entry.id in recorded:
            continue
        if any(entry.tag in p["comment"] for p in positions):
            continue
        if entry.action == "limit" and not db.scalar(
            select(Mt5Deal.id).where(
                Mt5Deal.connection_id == row.id,
                Mt5Deal.entry == "in",
                Mt5Deal.comment.contains(entry.tag),
            )
        ):
            continue  # a limit order that never filled has no position to record
        if seen <= as_utc(entry.finished_at) + CLOSE_GRACE or not in_step:
            continue
        _record_close(db, row, dep, entry, now)


def _record_close(
    db: Session, row: Mt5Connection, dep: Mt5Deployment, entry: Mt5Order, now: datetime
) -> None:
    opened = db.scalar(
        select(Mt5Deal)
        .where(
            Mt5Deal.connection_id == row.id,
            Mt5Deal.entry == "in",
            Mt5Deal.comment.contains(entry.tag),
        )
        .order_by(Mt5Deal.time_msc)
    )
    # How long this position has been missing from the terminal's list, as seen by this process.
    waited = now - _VANISHED.setdefault(entry.id, now)
    if opened is None:
        if waited >= DEALS_WAIT:
            _event(
                db,
                dep,
                "closed",
                "a position of the bot is gone; its deals were not found",
                now,
                entry.id,
            )
            _VANISHED.pop(entry.id, None)
        return
    deals = list(
        db.scalars(
            select(Mt5Deal)
            .where(Mt5Deal.connection_id == row.id, Mt5Deal.position_id == opened.position_id)
            .order_by(Mt5Deal.time_msc)
        )
    )
    outs = [d for d in deals if d.entry != "in"]
    if not outs:
        # The bridge's deal count can lag a closing deal; wait for it before giving up.
        if waited >= DEALS_WAIT:
            _event(
                db,
                dep,
                "closed",
                "a position of the bot is gone; no closing deal was found",
                now,
                entry.id,
            )
            _VANISHED.pop(entry.id, None)
        return
    last = outs[-1]
    note = last.comment.lower()
    if "sl" in note.split("[")[-1][:3]:
        how = f"stop loss hit at {clean.show(last.price)}"
    elif "tp" in note.split("[")[-1][:3]:
        how = f"take profit hit at {clean.show(last.price)}"
    elif db.scalar(
        select(Mt5Order.id).where(
            Mt5Order.source == bots.source_of(dep),
            Mt5Order.action == "close_position",
            Mt5Order.status == "done",
            Mt5Order.position_ticket == opened.position_id,
        )
    ):
        how = f"closed by the bot's exit order at {clean.show(last.price)}"
    else:
        how = f"closed outside the bot at {clean.show(last.price)}"
    net = sum((d.profit + d.swap + d.commission for d in deals), Decimal(0))
    net = net.quantize(Decimal("0.01"), ROUND_HALF_UP)
    currency = (row.account_json or {}).get("currency", "")
    _event(
        db,
        dep,
        "closed",
        f"position {opened.position_id} {how}; result {format(net, 'f')} {currency}",
        now,
        entry.id,
    )
    _VANISHED.pop(entry.id, None)


# ------------------------------------------------------------------ after a restart


def recover(factory: sessionmaker[Session], now: datetime) -> int:
    """Running bots need no rebuilding: their state is read from the stored orders and the
    terminal's position list on each check-in. This only notes the restart on each bot, and ends a
    start that was waiting for a history request the restart cannot finish."""
    with factory() as db:
        deps = list(db.scalars(select(Mt5Deployment).where(Mt5Deployment.status.in_(bots.LIVE))))
        for dep in deps:
            _event(
                db, dep, "restart", "the backend restarted; state is rebuilt from stored rows", now
            )
        # A bar that was being evaluated when the process stopped has a decision row that never
        # finished. It is closed as interrupted: the bar is not evaluated again.
        db.execute(
            update(Mt5Decision)
            .where(Mt5Decision.outcome == "evaluating")
            .values(
                outcome="interrupted",
                reason="the backend stopped while this bar was being evaluated; no action",
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return len(deps)
