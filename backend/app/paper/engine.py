"""Incremental paper engine (M6, docs/07 Part B). Pure: no database access.

Applies the same rules as `backtest.simulator.simulate` (shared fill, sizing, and exit helpers)
but is driven in steps. Each `advance` call processes the bars after the saved cursor and returns
the events it produced. The state is JSON-serialisable, so a restart resumes exactly where the
previous step stopped.

Per bar i, processed only when bar i+1 is available (no decision is taken on the last
available bar):
 1. A pending order decided on bar i-1 fills at the open of bar i. Exits always run; entries
    pass risk checks.
 2. Stop, then target, on bars after the fill bar (stop first on a shared bar).
 3. MIS square-off at the close of the last bar of the IST day.
 4. A decision for bar i+1 is made from bar i only. Entry signals are dropped by the kill switch
    and the daily loss limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, cast

from app.backtest.costs import CostBreakdown, Side
from app.backtest.exit_fill import STOP, TARGET, exit_fill, exit_reason
from app.backtest.simulator import (
    TIME_EXIT,
    SimConfig,
    TradeRecord,
    atr_indicator_id,
    buy_fill,
    expiry_on,
    loss_limit_hit,
    lot_for,
    plan_entry,
    ratchet_stop,
    raw_ohlc,
    rolled_quantity,
    sell_fill,
    stop_and_target,
    stop_reason,
    time_exit_due,
)
from app.core.money import money
from app.core.time import as_utc, to_ist
from app.fno.continuous import RawQuote
from app.fno.costs import FnOCostModel
from app.fno.expiry import entry_blocked
from app.fno.margin import order_margin
from app.live.errors import LiveDataGap
from app.options.pricer import settlement
from app.options.selection import OptionContract
from app.paper.risk import (
    RULE_DATA_GAP,
    RULE_EXPIRY,
    RULE_FORCE_EXIT,
    RULE_KILL_SWITCH,
    RULE_LOT_SIZE,
    RULE_MARGIN,
    RULE_MAX_DAILY_LOSS,
    RULE_QUOTE,
    RULE_SIZING,
    RiskLimits,
    check_entry,
)
from app.signals.sources import RuleSignals, SignalSource
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import Bar, Values, prepare

ZERO = Decimal("0")
ENTER = "ENTER"
ENTER_SHORT = "ENTER_SHORT"
EXIT = "EXIT"
BUY: Final = "BUY"
SELL: Final = "SELL"
SQUARE_OFF = "MIS square-off at session end"
TARGET_REASON = "target hit"
EXIT_REASON = "exit rules satisfied"
FORCE_REASON = "forced exit: no usable quote"
ENTRY_REASON = "entry signal"
COST_FIELDS = ("brokerage", "stt", "exchange_txn", "sebi_fee", "stamp_duty", "gst")


def state_holds_position(state_json: dict[str, Any] | None) -> bool:
    """True when a saved deployment state holds an open position (D89)."""
    return state_json is not None and state_json.get("position") is not None


def _fill_side(kind: str, position: OpenPosition | None) -> str:
    """BUY or SELL for a pending order: an entry buys (or sells short); an exit closes the side."""
    if kind == EXIT:
        return "BUY" if position is not None and position.side == "SHORT" else "SELL"
    return "SELL" if kind == ENTER_SHORT else "BUY"


def _touched(
    pos: OpenPosition, raw_high: Decimal, raw_low: Decimal
) -> tuple[str, Decimal, str] | None:
    """The stop, then the target, when this bar touched it (stop first on a shared bar)."""
    long_pos = pos.side != "SHORT"
    if (raw_low <= pos.stop) if long_pos else (raw_high >= pos.stop):
        return STOP, pos.stop, stop_reason(pos)
    if pos.target is None:
        return None
    if (raw_high >= pos.target) if long_pos else (raw_low <= pos.target):
        return TARGET, pos.target, TARGET_REASON
    return None


def _silent_for(
    state: EngineState, pos: OpenPosition, bar_ts: datetime, span: timedelta | None
) -> timedelta:
    """Time since the last usable quote, not counting the bar that quote covered (D89)."""
    covered_until = (state.last_quote_ts or pos.entry_ts) + (span or timedelta(0))
    return bar_ts - covered_until


def _close_premium_gap(state: EngineState, config: SimConfig) -> list[Event]:
    """One DATA_GAP notice for the bars skipped for a missing premium, then clear the run (D89)."""
    if state.gap_start is None or state.gap_end is None:
        return []
    start, end = state.gap_start, state.gap_end
    minutes = (
        config.session_minutes(start, end)
        if config.session_minutes is not None
        else int((end - start).total_seconds() // 60)
    )
    reason = (
        f"no stored premium for {state.gap_symbol}: {minutes} session minute(s) missing, "
        f"{to_ist(start):%H:%M}-{to_ist(end):%H:%M} IST; bars skipped, processing continues (D89)"
    )
    state.gap_symbol, state.gap_start, state.gap_end = "", None, None
    return [Notice(start, RULE_DATA_GAP, reason, "INFO")]


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _dt(value: str | None) -> datetime | None:
    return None if value is None else as_utc(datetime.fromisoformat(value))


def _costs_to_json(c: CostBreakdown) -> dict[str, str]:
    return {name: str(getattr(c, name)) for name in COST_FIELDS}


def _costs_from_json(data: dict[str, Any]) -> CostBreakdown:
    return CostBreakdown(**{name: Decimal(data[name]) for name in COST_FIELDS})


@dataclass
class OpenPosition:
    qty: int
    entry_price: Decimal
    entry_ts: datetime
    entry_value: Decimal
    buy_costs: CostBreakdown
    stop: Decimal
    target: Decimal | None
    min_low: Decimal
    max_high: Decimal
    side: str = "LONG"  # missing on deployments saved before shorts: treat as long
    instrument_id: str = ""
    margin: Decimal = ZERO
    entry_costs: CostBreakdown | None = None
    option_leg: OptionContract | None = None
    trailed: bool = False  # the trailing stop has moved the stop from its entry level

    def to_json(self) -> dict[str, Any]:
        payload = {
            "qty": self.qty,
            "entry_price": str(self.entry_price),
            "entry_ts": self.entry_ts.isoformat(),
            "entry_value": str(self.entry_value),
            "buy_costs": _costs_to_json(self.buy_costs),
            "stop": str(self.stop),
            "target": None if self.target is None else str(self.target),
            "min_low": str(self.min_low),
            "max_high": str(self.max_high),
            "side": self.side,
            "instrument_id": self.instrument_id,
            "margin": str(self.margin),
            "entry_costs": None if self.entry_costs is None else _costs_to_json(self.entry_costs),
        }
        if self.option_leg is not None:
            payload["option_leg"] = self.option_leg.to_json()
        if self.trailed:
            payload["trailed"] = True
        return payload

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenPosition:
        entry_costs = data.get("entry_costs")
        return cls(
            qty=int(data["qty"]),
            entry_price=Decimal(data["entry_price"]),
            entry_ts=_dt(data["entry_ts"]) or datetime.min,
            entry_value=Decimal(data["entry_value"]),
            buy_costs=_costs_from_json(data["buy_costs"]),
            stop=Decimal(data["stop"]),
            target=None if data["target"] is None else Decimal(data["target"]),
            min_low=Decimal(data["min_low"]),
            max_high=Decimal(data["max_high"]),
            side=str(data.get("side") or "LONG"),
            option_leg=None
            if not data.get("option_leg")
            else OptionContract.from_json(data["option_leg"]),
            instrument_id=str(data.get("instrument_id") or ""),
            margin=Decimal(data.get("margin") or "0"),
            entry_costs=None if not entry_costs else _costs_from_json(entry_costs),
            trailed=bool(data.get("trailed", False)),
        )


@dataclass
class PendingOrder:
    kind: str  # ENTER or EXIT
    signal_ts: datetime  # the bar whose close produced the decision
    option_leg: OptionContract | None = None
    exit_kind: str = ""  # STOP or TARGET, when a touched level waits for a usable quote (D83)
    exit_level: Decimal | None = None
    exit_reason: str = ""


@dataclass
class EngineState:
    cursor_ts: datetime | None = None
    pending: PendingOrder | None = None
    position: OpenPosition | None = None
    realized_by_day: dict[str, Decimal] = field(
        default_factory=dict
    )  # IST date -> net realized P&L
    blocked_days: list[str] = field(
        default_factory=list
    )  # IST dates where the daily loss limit stopped entries
    data_halt_ts: datetime | None = (
        None  # set by the service when a blocking data flag stops processing
    )
    last_quote_ts: datetime | None = None  # bar of the last usable quote for a held option (D89)
    force_raised: bool = False  # the force-exit alert was raised for this position (D89)
    gap_symbol: str = ""  # an open run of bars skipped for a missing premium (D89)
    gap_start: datetime | None = None
    gap_end: datetime | None = None  # end of the last skipped bar

    def to_json(self) -> dict[str, Any]:
        pending: dict[str, Any] | None = None
        if self.pending is not None:
            pending = {"kind": self.pending.kind, "signal_ts": self.pending.signal_ts.isoformat()}
            if self.pending.option_leg is not None:
                pending["option_leg"] = self.pending.option_leg.to_json()
            if self.pending.exit_level is not None or self.pending.exit_reason:
                pending["exit_kind"] = self.pending.exit_kind
                pending["exit_level"] = (
                    None if self.pending.exit_level is None else str(self.pending.exit_level)
                )
                pending["exit_reason"] = self.pending.exit_reason
        return {
            "cursor_ts": _iso(self.cursor_ts),
            "pending": pending,
            "position": None if self.position is None else self.position.to_json(),
            "realized_by_day": {k: str(v) for k, v in sorted(self.realized_by_day.items())},
            "blocked_days": sorted(self.blocked_days),
            "data_halt_ts": _iso(self.data_halt_ts),
            "last_quote_ts": _iso(self.last_quote_ts),
            "force_raised": self.force_raised,
            "gap_symbol": self.gap_symbol,
            "gap_start": _iso(self.gap_start),
            "gap_end": _iso(self.gap_end),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> EngineState:
        pending = data.get("pending")
        position = data.get("position")
        return cls(
            cursor_ts=_dt(data.get("cursor_ts")),
            pending=None
            if pending is None
            else PendingOrder(
                kind=pending["kind"],
                signal_ts=_dt(pending["signal_ts"]) or datetime.min,
                option_leg=None
                if not pending.get("option_leg")
                else OptionContract.from_json(pending["option_leg"]),
                exit_kind=str(pending.get("exit_kind", "")),
                exit_level=None
                if pending.get("exit_level") is None
                else Decimal(pending["exit_level"]),
                exit_reason=str(pending.get("exit_reason", "")),
            ),
            position=None if position is None else OpenPosition.from_json(position),
            realized_by_day={k: Decimal(v) for k, v in data.get("realized_by_day", {}).items()},
            blocked_days=list(data.get("blocked_days", [])),
            data_halt_ts=_dt(data.get("data_halt_ts")),
            last_quote_ts=_dt(data.get("last_quote_ts")),
            force_raised=bool(data.get("force_raised", False)),
            gap_symbol=str(data.get("gap_symbol", "")),
            gap_start=_dt(data.get("gap_start")),
            gap_end=_dt(data.get("gap_end")),
        )


@dataclass(frozen=True)
class Fill:
    side: str  # BUY or SELL
    kind: str  # ENTER or EXIT: the intent of the order
    ts: datetime
    qty: int
    price: Decimal  # fill price after slippage and tick rounding, or the stop/target fill
    ref_price: Decimal  # reference before slippage: bar open or close, or the stop/target level
    reason: str
    costs: CostBreakdown
    trade: TradeRecord | None = None  # set on exits
    cash_legs: tuple[tuple[str, Decimal], ...] = ()  # empty keeps the equity notional ledger posts
    margin: Decimal = ZERO
    instrument_id: str = ""
    cash_model: str = "notional"


@dataclass(frozen=True)
class Block:
    ts: datetime
    rule: str
    reason: str
    side: str | None = None  # set when a rejected order existed (qty and price known)
    qty: int | None = None
    price: Decimal | None = None


@dataclass(frozen=True)
class Notice:
    """A record that places or rejects no order: a skipped data gap or a forced exit (D89)."""

    ts: datetime
    rule: str
    reason: str
    decision: str  # INFO for a skipped gap, ALERT for a forced exit


Event = Fill | Block | Notice


@dataclass
class AdvanceResult:
    events: list[Event]
    cash: Decimal
    processed: int


def advance(
    dsl: StrategyDSL,
    bars: list[Bar],
    state: EngineState,
    config: SimConfig,
    limits: RiskLimits,
    cash: Decimal,
    from_ts: datetime,
    signals: SignalSource | None = None,
) -> AdvanceResult:
    """Process every bar after `state.cursor_ts` that has a successor in `bars`. Mutates `state`.

    `signals` answers the entry and exit questions at each bar close. The default is the
    strategy's own rules; an outside source (D96) goes through every check below unchanged.

    `bars` must be a prefix-consistent series starting at the same first bar on every call.
    Bars before `from_ts` only warm up indicators, as in the simulator.
    """
    events: list[Event] = []
    n = len(bars)
    if n < 2:
        return AdvanceResult(events, cash, 0)

    values: Values = prepare(dsl, bars)
    source: SignalSource = signals if signals is not None else RuleSignals(dsl, bars, values)
    atr_id = atr_indicator_id(dsl)
    index_of = {b.ts: k for k, b in enumerate(bars)}
    days = [to_ist(b.ts).date() for b in bars]
    first = next((i for i, b in enumerate(bars) if b.ts >= from_ts), n)
    # The bar before the first in-range bar may decide, as in the simulator (`i + 1 >= first`).
    start = max(first - 1, 0)
    if state.cursor_ts is not None:
        start = max(start, next((i for i, b in enumerate(bars) if b.ts > state.cursor_ts), n))

    processed = 0
    for i in range(start, n - 1):
        bar = bars[i]
        day = days[i]
        day_key = day.isoformat()
        last_of_day = days[i + 1] != day
        close_ts = bars[i + 1].ts

        und_open, und_high, und_low, und_close = raw_ohlc(bar, config)
        quote = config.quotes.get(bar.ts) if config.quotes is not None else None
        pending_preview = state.pending
        active_leg: OptionContract | None = None
        pricer = config.option_pricer
        if pricer is not None:
            if state.position is not None and state.position.option_leg is not None:
                active_leg = state.position.option_leg
            elif pending_preview is not None and pending_preview.kind in (ENTER, ENTER_SHORT):
                active_leg = pending_preview.option_leg
        expiry: date | None
        if active_leg is not None and pricer is not None:
            try:
                raw_open, raw_high, raw_low, raw_close = pricer.ohlc(
                    und_open,
                    und_high,
                    und_low,
                    und_close,
                    bar.ts,
                    active_leg,
                )
            except LiveDataGap as gap:
                if state.gap_start is None or state.gap_symbol != gap.symbol:
                    events.extend(_close_premium_gap(state, config))
                    state.gap_symbol, state.gap_start = gap.symbol, bar.ts
                state.gap_end = bar.ts + (config.bar_span or timedelta(0))
                state.cursor_ts = bar.ts
                processed += 1
                continue
            events.extend(_close_premium_gap(state, config))
            expiry = active_leg.expiry
        else:
            events.extend(_close_premium_gap(state, config))
            raw_open, raw_high, raw_low, raw_close = und_open, und_high, und_low, und_close
            expiry = (
                quote.expiry
                if quote is not None and quote.expiry is not None
                else config.expiry_date
            )

        # 1. A pending order fills at this bar's open. An exit beats a roll on the same open.
        pending, state.pending = state.pending, None
        pending_leg = None
        if pending is not None:
            pending_leg = pending.option_leg or (
                state.position.option_leg if state.position is not None else None
            )
        if pending is not None and config.live_fill is not None and pending_leg is not None:
            price, reason = config.live_fill(
                bar.ts, _fill_side(pending.kind, state.position), pending_leg
            )
            if reason is not None:
                events.append(Block(bar.ts, RULE_QUOTE, reason))
                if pending.kind == EXIT:
                    state.pending = pending  # an exit waits for a usable quote (D83)
                pending = None
            else:
                raw_open = cast(Decimal, price)  # the gate gives a price when it gives no reason
        if pending is not None:
            waiting_level = pending.exit_level
            if pending.kind == EXIT and state.position is not None and waiting_level is not None:
                long_exit = state.position.side != "SHORT"
                fill = exit_fill(
                    pending.exit_kind,
                    long_position=long_exit,
                    level=waiting_level,
                    bar_price=raw_open,
                )
                reason = exit_reason(pending.exit_reason, fill.gap_through)
                if long_exit:
                    cash = _close(
                        state, config, bar, fill.price, waiting_level, reason, events, cash
                    )
                else:
                    cash = _cover(
                        state, config, bar, fill.price, waiting_level, reason, events, cash
                    )
            elif pending.kind == EXIT and state.position is not None:
                if state.position.side == "SHORT":
                    cash = _cover(
                        state,
                        config,
                        bar,
                        buy_fill(raw_open, config),
                        raw_open,
                        pending.exit_reason or EXIT_REASON,
                        events,
                        cash,
                    )
                else:
                    cash = _close(
                        state,
                        config,
                        bar,
                        sell_fill(raw_open, config),
                        raw_open,
                        pending.exit_reason or EXIT_REASON,
                        events,
                        cash,
                    )
            elif pending.kind in (ENTER, ENTER_SHORT) and state.position is None:
                if entry_blocked(day, expiry, config.no_entry_days_before_expiry):
                    events.append(Block(bar.ts, RULE_EXPIRY, "no new entries this close to expiry"))
                else:
                    cash = _enter(
                        dsl,
                        values,
                        atr_id,
                        index_of[pending.signal_ts],
                        state,
                        config,
                        limits,
                        bar,
                        cash,
                        events,
                        "SHORT" if pending.kind == ENTER_SHORT else "LONG",
                        raw_open,
                        active_leg.symbol
                        if active_leg is not None
                        else (quote.instrument_id if quote is not None else ""),
                        spot=und_open,
                        option_leg=active_leg,
                    )
        elif (
            state.position is not None
            and state.position.entry_ts < bar.ts
            and quote is not None
            and quote.roll_from_id
            and quote.roll_from_open is not None
            and quote.roll_to_open is not None
        ):
            cash = _roll(state, config, dsl, values, atr_id, i, bar, quote, events, cash)

        # 2. Stop, then target, on bars after the fill bar. An option leg is priced from its bid or
        # ask at the bar's close (D83). A held option with no usable quote for too long is
        # force-exited by a pending order that fills at the next bar's open (D45, D89).
        pos = state.position
        if pos is None or pos.entry_ts == bar.ts:
            state.last_quote_ts = None
            state.force_raised = False
        if pos is not None and pos.entry_ts < bar.ts:
            pos.min_low = min(pos.min_low, raw_low)
            pos.max_high = max(pos.max_high, raw_high)
            long_pos = pos.side != "SHORT"
            leg = pos.option_leg
            quote_price: Decimal | None = None
            quote_reason = ""
            if leg is not None and config.live_fill is not None:
                quoted, refused = config.live_fill(close_ts, SELL if long_pos else BUY, leg)
                if refused is None and quoted is not None:
                    quote_price = quoted
                else:
                    quote_reason = refused or "no quote at the bar"
                if (
                    config.force_exit_after is not None
                    and not state.force_raised
                    and _silent_for(state, pos, bar.ts, config.bar_span) > config.force_exit_after
                ):
                    state.force_raised = True
                    minutes = int(config.force_exit_after.total_seconds() // 60)
                    events.append(
                        Notice(
                            bar.ts,
                            RULE_FORCE_EXIT,
                            f"no usable option quote for over {minutes} min; "
                            "exit decided at this bar's close, fills at the next open (D89)",
                            "ALERT",
                        )
                    )
                    if state.pending is None:
                        state.pending = PendingOrder(
                            kind=EXIT, signal_ts=bar.ts, option_leg=leg, exit_reason=FORCE_REASON
                        )
                if quote_price is not None:
                    state.last_quote_ts = bar.ts
            pos = state.position
            hit = _touched(pos, raw_high, raw_low) if pos is not None else None
            if hit is not None:
                kind, level, base = hit
                bar_price = raw_open
                if leg is not None and config.live_fill is not None:
                    if quote_price is None:
                        events.append(Block(bar.ts, RULE_QUOTE, quote_reason))
                        if state.pending is None:
                            state.pending = PendingOrder(
                                kind=EXIT,
                                signal_ts=bar.ts,
                                option_leg=leg,
                                exit_kind=kind,
                                exit_level=level,
                                exit_reason=base,
                            )
                        hit = None
                    else:
                        bar_price = quote_price
            if hit is not None:
                fill = exit_fill(kind, long_position=long_pos, level=level, bar_price=bar_price)
                reason = exit_reason(base, fill.gap_through)
                state.pending = None
                if long_pos:
                    cash = _close(state, config, bar, fill.price, level, reason, events, cash)
                else:
                    cash = _cover(state, config, bar, fill.price, level, reason, events, cash)
            elif state.position is not None and state.pending is None:
                # Trail only when nothing is waiting to exit at a level already touched (D99).
                ratchet_stop(dsl, state.position, values, atr_id, i, config.tick_size)

        # 3. Expiry, then MIS square-off. Equity (MIS, no expiry) only takes the second branch.
        if state.position is not None and expiry is not None and day == expiry and last_of_day:
            exit_px = raw_close
            intrinsic = None
            if active_leg is not None:
                exit_px = settlement(active_leg.right, active_leg.strike, und_close)
                intrinsic = exit_px * state.position.qty
            if state.position.side == "SHORT":
                cash = _cover(
                    state, config, bar, buy_fill(exit_px, config), exit_px, "EXPIRY", events, cash
                )
            else:
                cash = _close(
                    state,
                    config,
                    bar,
                    sell_fill(exit_px, config),
                    exit_px,
                    "EXPIRY",
                    events,
                    cash,
                    intrinsic=intrinsic,
                )
        if state.position is not None and last_of_day and config.product == "MIS":
            if state.position.side == "SHORT":
                cash = _cover(
                    state,
                    config,
                    bar,
                    buy_fill(raw_close, config),
                    raw_close,
                    SQUARE_OFF,
                    events,
                    cash,
                )
            else:
                cash = _close(
                    state,
                    config,
                    bar,
                    sell_fill(raw_close, config),
                    raw_close,
                    SQUARE_OFF,
                    events,
                    cash,
                )

        # 4. Decide for bar i+1 using bar i only.
        if not last_of_day:
            timed_out = time_exit_due(dsl, bars[i + 1].ts)
            if state.position is None:
                long_ok = not timed_out and source.long_entry(i)
                short_ok = not timed_out and source.short_entry(i)
                if long_ok and short_ok:
                    events.append(
                        Block(bar.ts, RULE_SIZING, "entry and short entry both true; neither taken")
                    )
                elif long_ok or short_ok:
                    if loss_limit_hit(dsl, state.realized_by_day.get(day_key, ZERO)):
                        if day_key not in state.blocked_days:
                            state.blocked_days.append(day_key)
                            events.append(
                                Block(
                                    bar.ts,
                                    RULE_MAX_DAILY_LOSS,
                                    "max daily loss reached; no new entries today",
                                )
                            )
                    elif limits.kill_switch:
                        events.append(
                            Block(bar.ts, RULE_KILL_SWITCH, "kill switch is on; entry not placed")
                        )
                    elif limits.entries_halt_rule is not None:
                        events.append(
                            Block(bar.ts, limits.entries_halt_rule, limits.entries_halt_reason)
                        )
                    else:
                        chosen = (
                            config.option_pricer.select(und_close, day)
                            if config.option_pricer is not None
                            else None
                        )
                        next_expiry = (
                            chosen.expiry
                            if chosen is not None
                            else expiry_on(config, bars[i + 1].ts)
                        )
                        if entry_blocked(
                            days[i + 1], next_expiry, config.no_entry_days_before_expiry
                        ):
                            events.append(
                                Block(bar.ts, RULE_EXPIRY, "no new entries this close to expiry")
                            )
                        else:
                            state.pending = PendingOrder(
                                kind=ENTER_SHORT if short_ok else ENTER,
                                signal_ts=bar.ts,
                                option_leg=chosen,
                            )
            elif (
                state.pending is None
                and state.position.side == "SHORT"
                and source.short_exit(i)
            ):
                state.pending = PendingOrder(kind=EXIT, signal_ts=bar.ts)
            elif (
                state.pending is None
                and state.position.side != "SHORT"
                and source.long_exit(i)
            ):
                state.pending = PendingOrder(kind=EXIT, signal_ts=bar.ts)
            elif state.pending is None and timed_out:
                state.pending = PendingOrder(kind=EXIT, signal_ts=bar.ts, exit_reason=TIME_EXIT)

        state.cursor_ts = bar.ts
        processed += 1

    return AdvanceResult(events, cash, processed)


def _enter(
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    state: EngineState,
    config: SimConfig,
    limits: RiskLimits,
    bar: Bar,
    cash: Decimal,
    events: list[Event],
    side: str = "LONG",
    raw_open: Decimal | None = None,
    instrument_id: str = "",
    spot: Decimal | None = None,
    option_leg: OptionContract | None = None,
) -> Decimal:
    ref = bar.open if raw_open is None else raw_open
    entry_side: Side = SELL if side == "SHORT" else BUY
    fill = sell_fill(ref, config) if side == "SHORT" else buy_fill(ref, config)
    plan, reason = plan_entry(
        dsl,
        values,
        atr_id,
        signal_index,
        fill,
        cash,
        config,
        side=side,
        trade_date=to_ist(bar.ts).date(),
        instrument_id=instrument_id,
        spot=spot,
    )
    if plan is None:
        events.append(Block(bar.ts, _rule_for(reason), reason, side=entry_side))
        return cash
    notional = plan.qty * fill
    margin = ZERO
    if config.margin_model is not None:
        und = None if spot is None else spot * plan.qty
        margin = order_margin(
            config.margin_model,
            notional,
            config.underlying,
            segment=config.segment,
            side=side,
            underlying_notional=und,
        )
    entry_cash = margin + config.cost_model.leg(entry_side, notional).total
    verdict = check_entry(
        replace(
            limits,
            lot_size=lot_for(config, to_ist(bar.ts).date(), instrument_id),
            margin_required=None if config.margin_model is None else entry_cash,
            free_cash=cash,
        ),
        plan.qty,
        notional,
        planned_loss=money(abs(fill - plan.stop) * plan.qty),
    )
    if verdict is not None:
        events.append(
            Block(bar.ts, verdict.rule, verdict.reason, side=entry_side, qty=plan.qty, price=fill)
        )
        return cash
    costs = config.cost_model.leg(entry_side, notional)
    state.position = OpenPosition(
        qty=plan.qty,
        entry_price=fill,
        entry_ts=bar.ts,
        entry_value=notional,
        buy_costs=costs,
        stop=plan.stop,
        target=plan.target,
        min_low=fill,
        max_high=fill,
        side=side,
        instrument_id=instrument_id,
        margin=margin,
        entry_costs=costs,
        option_leg=option_leg,
    )
    kind = ENTER_SHORT if side == "SHORT" else ENTER
    if margin > 0:
        legs = (("MARGIN_BLOCK", -margin), ("FEE", -costs.total))
        events.append(
            Fill(
                entry_side,
                kind,
                bar.ts,
                plan.qty,
                fill,
                ref,
                ENTRY_REASON,
                costs,
                cash_legs=legs,
                margin=margin,
                instrument_id=instrument_id,
                cash_model="margin",
            )
        )
        return cash - margin - costs.total
    events.append(
        Fill(
            entry_side,
            kind,
            bar.ts,
            plan.qty,
            fill,
            ref,
            ENTRY_REASON,
            costs,
            instrument_id=instrument_id,
        )
    )
    if side == "SHORT":
        return cash + notional - costs.total
    return cash - notional - costs.total


def _cover(
    state: EngineState,
    config: SimConfig,
    bar: Bar,
    price: Decimal,
    ref_price: Decimal,
    reason: str,
    events: list[Event],
    cash: Decimal,
) -> Decimal:
    pos = state.position
    if pos is None:
        raise RuntimeError("cover called without an open position")
    value = pos.qty * price
    costs = config.cost_model.leg("BUY", value)
    entry_costs = pos.entry_costs or pos.buy_costs
    trade = _trade_from(pos, bar.ts, price, reason, costs, entry_costs)
    day_key = to_ist(bar.ts).date().isoformat()
    state.realized_by_day[day_key] = state.realized_by_day.get(day_key, ZERO) + trade.net_pnl
    state.position = None
    if pos.margin > 0:
        pnl = (pos.entry_price - price) * pos.qty
        legs = (("MARGIN_RELEASE", pos.margin), ("TRADE", pnl), ("FEE", -costs.total))
        events.append(
            Fill(
                BUY,
                EXIT,
                bar.ts,
                pos.qty,
                price,
                ref_price,
                reason,
                costs,
                trade,
                cash_legs=legs,
                margin=pos.margin,
                instrument_id=pos.instrument_id,
                cash_model="margin",
            )
        )
        return cash + pos.margin + pnl - costs.total
    events.append(
        Fill(
            BUY,
            EXIT,
            bar.ts,
            pos.qty,
            price,
            ref_price,
            reason,
            costs,
            trade,
            instrument_id=pos.instrument_id,
        )
    )
    return cash - value - costs.total


def _roll(
    state: EngineState,
    config: SimConfig,
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    index: int,
    bar: Bar,
    quote: RawQuote,
    events: list[Event],
    cash: Decimal,
) -> Decimal:
    pos = state.position
    if pos is None or quote.roll_from_open is None or quote.roll_to_open is None:
        return cash
    side = pos.side
    try:
        qty = rolled_quantity(
            config, pos.qty, to_ist(bar.ts).date(), pos.instrument_id, quote.instrument_id
        )
    except ValueError as exc:
        events.append(Block(bar.ts, RULE_LOT_SIZE, str(exc)))
        return cash
    if side == "SHORT":
        cash = _cover(
            state,
            config,
            bar,
            buy_fill(quote.roll_from_open, config),
            quote.roll_from_open,
            "ROLLOVER",
            events,
            cash,
        )
        fill = sell_fill(quote.roll_to_open, config)
        entry_side: Side = SELL
    else:
        cash = _close(
            state,
            config,
            bar,
            sell_fill(quote.roll_from_open, config),
            quote.roll_from_open,
            "ROLLOVER",
            events,
            cash,
        )
        fill = buy_fill(quote.roll_to_open, config)
        entry_side = BUY
    levels = stop_and_target(dsl, values, atr_id, index, fill, config, side)
    if isinstance(levels, str):
        events.append(Block(bar.ts, RULE_SIZING, levels))
        return cash
    stop, target = levels
    notional = qty * fill
    margin = ZERO
    if config.margin_model is not None:
        margin = config.margin_model.required(notional, config.underlying)
        costs_total = config.cost_model.leg(entry_side, notional).total
        if cash < margin + costs_total:
            events.append(
                Block(
                    bar.ts,
                    RULE_MARGIN,
                    "rollover close filled; reopen skipped, free cash below margin",
                )
            )
            return cash
    costs = config.cost_model.leg(entry_side, notional)
    state.position = OpenPosition(
        qty=qty,
        entry_price=fill,
        entry_ts=bar.ts,
        entry_value=notional,
        buy_costs=costs,
        stop=stop,
        target=target,
        min_low=fill,
        max_high=fill,
        side=side,
        instrument_id=quote.instrument_id,
        margin=margin,
        entry_costs=costs,
    )
    kind = ENTER_SHORT if side == "SHORT" else ENTER
    if margin > 0:
        legs = (("MARGIN_BLOCK", -margin), ("FEE", -costs.total))
        events.append(
            Fill(
                entry_side,
                kind,
                bar.ts,
                qty,
                fill,
                quote.roll_to_open,
                "ROLLOVER",
                costs,
                cash_legs=legs,
                margin=margin,
                instrument_id=quote.instrument_id,
                cash_model="margin",
            )
        )
        return cash - margin - costs.total
    events.append(
        Fill(
            entry_side,
            kind,
            bar.ts,
            qty,
            fill,
            quote.roll_to_open,
            "ROLLOVER",
            costs,
            instrument_id=quote.instrument_id,
        )
    )
    return cash + notional - costs.total if side == "SHORT" else cash - notional - costs.total


def _trade_from(
    pos: OpenPosition,
    exit_ts: datetime,
    price: Decimal,
    reason: str,
    buy_costs: CostBreakdown,
    sell_costs: CostBreakdown,
) -> TradeRecord:
    qty = Decimal(pos.qty)
    if pos.side == "SHORT":
        mae, mfe = (pos.entry_price - pos.max_high) * qty, (pos.entry_price - pos.min_low) * qty
    else:
        mae, mfe = (pos.min_low - pos.entry_price) * qty, (pos.max_high - pos.entry_price) * qty
    return TradeRecord(
        qty=pos.qty,
        entry_ts=pos.entry_ts,
        entry_price=pos.entry_price,
        exit_ts=exit_ts,
        exit_price=price,
        exit_reason=reason,
        entry_value=pos.entry_value,
        exit_value=pos.qty * price,
        buy_costs=buy_costs,
        sell_costs=sell_costs,
        mae=mae,
        mfe=mfe,
        side=pos.side,
        instrument_id=pos.instrument_id,
        margin=pos.margin,
    )


def _rule_for(reason: str) -> str:
    if reason.startswith("LOT_SIZE"):
        return RULE_LOT_SIZE
    if reason.startswith("MARGIN"):
        return RULE_MARGIN
    if reason.startswith("EXPIRY"):
        return RULE_EXPIRY
    return RULE_SIZING


def _close(
    state: EngineState,
    config: SimConfig,
    bar: Bar,
    price: Decimal,
    ref_price: Decimal,
    reason: str,
    events: list[Event],
    cash: Decimal,
    intrinsic: Decimal | None = None,
) -> Decimal:
    pos = state.position
    if pos is None:
        raise RuntimeError("close called without an open position")
    value = pos.qty * price
    if intrinsic is not None and isinstance(config.cost_model, FnOCostModel):
        costs = config.cost_model.leg("SELL", value, intrinsic=intrinsic)
    else:
        costs = config.cost_model.leg("SELL", value)
    trade = _trade_from(pos, bar.ts, price, reason, pos.buy_costs, costs)
    day_key = to_ist(bar.ts).date().isoformat()
    state.realized_by_day[day_key] = state.realized_by_day.get(day_key, ZERO) + trade.net_pnl
    state.position = None
    if pos.margin > 0:
        pnl = (price - pos.entry_price) * pos.qty
        legs = (("MARGIN_RELEASE", pos.margin), ("TRADE", pnl), ("FEE", -costs.total))
        events.append(
            Fill(
                SELL,
                EXIT,
                bar.ts,
                pos.qty,
                price,
                ref_price,
                reason,
                costs,
                trade,
                cash_legs=legs,
                margin=pos.margin,
                instrument_id=pos.instrument_id,
                cash_model="margin",
            )
        )
        return cash + pos.margin + pnl - costs.total
    events.append(
        Fill(
            SELL,
            EXIT,
            bar.ts,
            pos.qty,
            price,
            ref_price,
            reason,
            costs,
            trade,
            instrument_id=pos.instrument_id,
        )
    )
    return cash + value - costs.total
