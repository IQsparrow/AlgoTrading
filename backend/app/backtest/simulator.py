"""Event-replay backtest for long-only intraday strategies (docs/07 Part A). Pure: no
database access.

Replay contract (no look-ahead):
- A decision at bar i uses only values and prices at bars <= i. Indicator values come from
  `strategies.engine.prepare`, which is prefix-consistent (tested).
- An order decided at bar i fills at the OPEN of bar i+1. Nothing fills at the decision bar's close.
- Stop and target are checked only on bars after the fill bar. If both are touched on one bar, the
  stop is assumed to fill first (conservative).
- Intraday (MIS) only: an open position is squared off at the close of the last bar of its IST day.
  Orders are not decided on a bar that has no later bar on the same IST day.
- Cash-only sizing: no leverage or margin is modelled. Percent sizing uses current cash
  (compounding).
- Slippage moves market fills against the trader by `slippage_bps`; fills are placed on the tick
  grid (buys round up, sells round down). Stop and target levels round up to the tick
  (conservative).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import Protocol

from app.backtest.costs import CostBreakdown, CostModel, Side
from app.backtest.exit_fill import STOP, TARGET, ExitFill, exit_fill, exit_reason
from app.backtest.partial_exits import (
    STOP_AT_ENTRY_HIT,
    Step,
    plan_steps,
    split_costs,
    split_money,
    step_reason,
    touched,
)
from app.core.time import to_ist
from app.core.valuation import OpenValue, account_equity
from app.fno.continuous import RawQuote
from app.fno.costs import FnOCostModel
from app.fno.expiry import entry_blocked
from app.fno.lots import qty_from_lots
from app.fno.margin import MarginModel, order_margin
from app.live.errors import LiveDataGap
from app.options.premium_breakout import BreakoutWatch, DayRecord
from app.options.pricer import OptionPricer, settlement
from app.options.selection import OptionContract
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import (
    Bar,
    Values,
    entry_allowed,
    exit_met,
    in_session,
    prepare,
    short_entry_allowed,
    short_exit_met,
)

ZERO = Decimal("0")
HUNDRED = Decimal("100")
BPS = Decimal("10000")


class SimulationError(ValueError):
    """The strategy cannot be simulated with these inputs. Reported to the user, never silently
    ignored."""


LiveFill = Callable[[datetime, str, OptionContract], tuple[Decimal | None, str | None]]


@dataclass(frozen=True)
class SimConfig:
    initial_capital: Decimal
    slippage_bps: Decimal
    lot_size: int
    tick_size: Decimal
    cost_model: CostModel | FnOCostModel
    segment: str = "EQ"
    product: str = "MIS"  # MIS squares off each IST day; NRML holds until exit, roll, or expiry
    expiry_date: date | None = None
    underlying: str = ""
    no_entry_days_before_expiry: int = 1
    margin_model: MarginModel | None = None
    quotes: Mapping[datetime, RawQuote] | None = None
    lot_on: Callable[[date, str], int] | None = None
    lots_override: int | None = None
    option_pricer: OptionPricer | None = None
    daily_bars: bool = False  # one bar per session: decisions are taken on every bar (D71)
    # Live option fills (D83): (fill time, BUY|SELL, leg) -> (price, None) or (None, reason).
    live_fill: LiveFill | None = None
    bar_span: timedelta | None = None  # live only: the span one bar covers (D89)
    force_exit_after: timedelta | None = None  # live only: held option without a usable quote (D89)
    session_minutes: Callable[[datetime, datetime], int] | None = None  # live only: gap length


@dataclass
class _Open:
    qty: int
    entry_price: Decimal
    entry_ts: datetime
    entry_index: int
    entry_value: Decimal
    buy_costs: CostBreakdown
    stop: Decimal
    target: Decimal | None
    min_low: Decimal
    max_high: Decimal
    side: str = "LONG"
    instrument_id: str = ""
    margin: Decimal = ZERO
    option_leg: OptionContract | None = None
    entry_costs: CostBreakdown | None = None
    trailed: bool = False  # the trailing stop has moved the stop from its entry level
    # Partial exits (D111). All stay at their defaults for a document without them.
    position: int = 0  # 1-based number of the position inside the run; 0 = not numbered
    steps: list[Step] = field(default_factory=list)  # steps still to be taken, nearest first
    stop_at_entry: bool = False  # the stop was moved to the entry price after a partial exit


@dataclass(frozen=True)
class LegFill:
    """One leg of a multi-leg option position: its own fills, costs and blocked capital."""

    action: str  # BUY or SELL at entry; the exit is the opposite order
    contract: OptionContract
    ratio: int
    qty: int
    entry_price: Decimal
    exit_price: Decimal
    entry_costs: CostBreakdown
    exit_costs: CostBreakdown
    margin: Decimal  # long leg: the premium paid; short leg: the margin model's requirement

    @property
    def gross_pnl(self) -> Decimal:
        change = (self.exit_price - self.entry_price) * self.qty
        return change if self.action == "BUY" else -change

    @property
    def costs(self) -> Decimal:
        return self.entry_costs.total + self.exit_costs.total

    @property
    def net_pnl(self) -> Decimal:
        return self.gross_pnl - self.costs


@dataclass(frozen=True)
class TradeRecord:
    qty: int
    entry_ts: datetime
    entry_price: Decimal
    exit_ts: datetime
    exit_price: Decimal
    exit_reason: str
    entry_value: Decimal
    exit_value: Decimal
    buy_costs: CostBreakdown
    sell_costs: CostBreakdown
    mae: Decimal  # most adverse excursion in money (<= 0)
    mfe: Decimal  # most favourable excursion in money (>= 0)
    side: str = "LONG"
    instrument_id: str = ""
    margin: Decimal = ZERO
    # D111. `position` links the rows of one position (0 = the run does not number positions).
    # `legs` is filled for a multi-leg option position only; see `app.backtest.multileg`.
    position: int = 0
    legs: tuple[LegFill, ...] = ()

    @property
    def gross_pnl(self) -> Decimal:
        if self.side == "SHORT":
            return self.entry_value - self.exit_value
        return self.exit_value - self.entry_value

    @property
    def costs(self) -> Decimal:
        return self.buy_costs.total + self.sell_costs.total

    @property
    def net_pnl(self) -> Decimal:
        return self.gross_pnl - self.costs


@dataclass(frozen=True)
class Skip:
    ts: datetime
    reason: str


@dataclass
class SimResult:
    trades: list[TradeRecord] = field(default_factory=list)
    equity: list[tuple[datetime, Decimal]] = field(default_factory=list)
    bars_in_position: int = 0
    turnover: Decimal = ZERO  # total traded value, both legs
    skipped: list[Skip] = field(default_factory=list)
    breakout_days: list[DayRecord] = field(default_factory=list)  # premium breakout only (D157)

    @property
    def final_equity(self) -> Decimal:
        return self.equity[-1][1]


@dataclass(frozen=True)
class Plan:
    qty: int
    stop: Decimal
    target: Decimal | None


class _Book:
    """Cash, the single open position, closed trades, and realized P&L per IST day."""

    def __init__(self, capital: Decimal, cost_model: CostModel | FnOCostModel) -> None:
        self.cash = capital
        self.cm = cost_model
        self.pos: _Open | None = None
        self.trades: list[TradeRecord] = []
        self.turnover = ZERO
        self.realized: dict[date, Decimal] = {}
        self.positions = 0  # positions opened so far; counted only for partial exits (D111)

    def equity(self, price: Decimal) -> Decimal:
        pos = self.pos
        if pos is None:
            return self.cash
        signed = -pos.qty if pos.side == "SHORT" else pos.qty
        return account_equity(self.cash, [OpenValue(signed, pos.entry_price, price, pos.margin)])

    def buy(
        self,
        bar: Bar,
        index: int,
        qty: int,
        fill: Decimal,
        stop: Decimal,
        target: Decimal | None,
        instrument_id: str = "",
    ) -> None:
        value = qty * fill
        costs = self.cm.leg("BUY", value)
        self.cash -= value + costs.total
        self.turnover += value
        self.pos = _Open(
            qty=qty,
            entry_price=fill,
            entry_ts=bar.ts,
            entry_index=index,
            entry_value=value,
            buy_costs=costs,
            stop=stop,
            target=target,
            min_low=fill,
            max_high=fill,
            instrument_id=instrument_id,
        )

    def sell(
        self, bar: Bar, price: Decimal, reason: str, *, intrinsic: Decimal | None = None
    ) -> TradeRecord:
        pos = self.pos
        if pos is None:
            raise RuntimeError("sell called without an open position")
        value = pos.qty * price
        costs = _sell_costs(self.cm, value, intrinsic)
        trade = _closed(pos, bar.ts, price, reason, pos.buy_costs, costs)
        if pos.margin > 0:
            self.cash += pos.margin + (price - pos.entry_price) * pos.qty - costs.total
        else:
            self.cash += value - costs.total
        self.turnover += value
        day = to_ist(bar.ts).date()
        self.realized[day] = self.realized.get(day, ZERO) + trade.net_pnl
        self.trades.append(trade)
        self.pos = None
        return trade

    def reduce(self, bar: Bar, qty: int, price: Decimal, reason: str) -> TradeRecord:
        """Close `qty` of the open position as its own trade row (a partial exit, D111). Exit
        costs are charged on this fill; the entry costs and the blocked margin are shared out by
        quantity, and what is left stays with the open remainder, so the rows of one position
        add up exactly to what was charged."""
        pos = self.pos
        if pos is None or not 0 < qty < pos.qty:
            raise RuntimeError("reduce needs an open position larger than the quantity closed")
        long_pos = pos.side != "SHORT"
        value = qty * price
        exit_costs = self.cm.leg("SELL" if long_pos else "BUY", value)
        entry_part, entry_rest = split_costs(pos.buy_costs, qty, pos.qty)
        margin_part = split_money(pos.margin, qty, pos.qty)
        part = _Open(
            qty=qty,
            entry_price=pos.entry_price,
            entry_ts=pos.entry_ts,
            entry_index=pos.entry_index,
            entry_value=qty * pos.entry_price,
            buy_costs=entry_part,
            stop=pos.stop,
            target=pos.target,
            min_low=pos.min_low,
            max_high=pos.max_high,
            side=pos.side,
            instrument_id=pos.instrument_id,
            margin=margin_part,
            position=pos.position,
        )
        if long_pos:
            trade = _closed(part, bar.ts, price, reason, entry_part, exit_costs)
        else:
            trade = _closed(part, bar.ts, price, reason, exit_costs, entry_part)
        if pos.margin > 0:
            move = (price - pos.entry_price) if long_pos else (pos.entry_price - price)
            self.cash += margin_part + move * qty - exit_costs.total
        elif long_pos:
            self.cash += value - exit_costs.total
        else:
            self.cash -= value + exit_costs.total
        self.turnover += value
        day = to_ist(bar.ts).date()
        self.realized[day] = self.realized.get(day, ZERO) + trade.net_pnl
        self.trades.append(trade)
        pos.qty -= qty
        pos.entry_value = pos.qty * pos.entry_price
        pos.buy_costs = entry_rest
        if pos.entry_costs is not None:
            pos.entry_costs = entry_rest
        pos.margin -= margin_part
        return trade

    def open_margin(
        self,
        bar: Bar,
        index: int,
        qty: int,
        fill: Decimal,
        stop: Decimal,
        target: Decimal | None,
        *,
        margin: Decimal,
        instrument_id: str,
    ) -> None:
        value = qty * fill
        costs = self.cm.leg("BUY", value)
        self.cash -= margin + costs.total
        self.turnover += value
        self.pos = _Open(
            qty=qty,
            entry_price=fill,
            entry_ts=bar.ts,
            entry_index=index,
            entry_value=value,
            buy_costs=costs,
            stop=stop,
            target=target,
            min_low=fill,
            max_high=fill,
            instrument_id=instrument_id,
            margin=margin,
            entry_costs=costs,
        )

    def open_short(
        self,
        bar: Bar,
        index: int,
        qty: int,
        fill: Decimal,
        stop: Decimal,
        target: Decimal | None,
        *,
        margin: Decimal,
        instrument_id: str,
    ) -> None:
        value = qty * fill
        costs = self.cm.leg("SELL", value)
        if margin > 0:
            self.cash -= margin + costs.total
        else:
            self.cash += value - costs.total
        self.turnover += value
        self.pos = _Open(
            qty=qty,
            entry_price=fill,
            entry_ts=bar.ts,
            entry_index=index,
            entry_value=value,
            buy_costs=costs,
            stop=stop,
            target=target,
            min_low=fill,
            max_high=fill,
            side="SHORT",
            instrument_id=instrument_id,
            margin=margin,
            entry_costs=costs,
        )

    def cover(self, bar: Bar, price: Decimal, reason: str) -> TradeRecord:
        pos = self.pos
        if pos is None:
            raise RuntimeError("cover called without an open position")
        value = pos.qty * price
        costs = self.cm.leg("BUY", value)
        entry_costs = pos.entry_costs or pos.buy_costs
        trade = _closed(pos, bar.ts, price, reason, costs, entry_costs)
        if pos.margin > 0:
            self.cash += pos.margin + (pos.entry_price - price) * pos.qty - costs.total
        else:
            self.cash -= value + costs.total
        self.turnover += value
        day = to_ist(bar.ts).date()
        self.realized[day] = self.realized.get(day, ZERO) + trade.net_pnl
        self.trades.append(trade)
        self.pos = None
        return trade


def _floor(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_FLOOR))


def _tick_up(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_CEILING) * tick


def _tick_down(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_FLOOR) * tick


def buy_fill(open_price: Decimal, cfg: SimConfig) -> Decimal:
    return _tick_up(open_price * (1 + cfg.slippage_bps / BPS), cfg.tick_size)


def sell_fill(price: Decimal, cfg: SimConfig) -> Decimal:
    return _tick_down(price * (1 - cfg.slippage_bps / BPS), cfg.tick_size)


def _sell_costs(
    cost_model: CostModel | FnOCostModel, value: Decimal, intrinsic: Decimal | None
) -> CostBreakdown:
    if intrinsic is not None and isinstance(cost_model, FnOCostModel):
        return cost_model.leg("SELL", value, intrinsic=intrinsic)
    return cost_model.leg("SELL", value)


def raw_ohlc(bar: Bar, cfg: SimConfig) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """Fills use the raw contract price. Indicator bars may be a continuous series (D57)."""
    quote = cfg.quotes.get(bar.ts) if cfg.quotes is not None else None
    if quote is None:
        return bar.open, bar.high, bar.low, bar.close
    return quote.open, quote.high, quote.low, quote.close


def expiry_on(cfg: SimConfig, ts: datetime) -> date | None:
    quote = cfg.quotes.get(ts) if cfg.quotes is not None else None
    if quote is not None and quote.expiry is not None:
        return quote.expiry
    return cfg.expiry_date


def _excursions(pos: _Open) -> tuple[Decimal, Decimal]:
    qty = Decimal(pos.qty)
    if pos.side == "SHORT":
        return (pos.entry_price - pos.max_high) * qty, (pos.entry_price - pos.min_low) * qty
    return (pos.min_low - pos.entry_price) * qty, (pos.max_high - pos.entry_price) * qty


def _closed(
    pos: _Open,
    exit_ts: datetime,
    price: Decimal,
    reason: str,
    buy_costs: CostBreakdown,
    sell_costs: CostBreakdown,
) -> TradeRecord:
    mae, mfe = _excursions(pos)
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
        position=pos.position,
    )


STOP_HIT = "stop loss hit"
TRAIL_HIT = "trailing stop hit"
TIME_EXIT = "time exit"
RULE_EXIT = "exit rules satisfied"


class _Trailable(Protocol):
    stop: Decimal
    max_high: Decimal
    min_low: Decimal
    side: str
    trailed: bool


def stop_reason(pos: _Trailable) -> str:
    return TRAIL_HIT if pos.trailed else STOP_HIT


def ratchet_stop(
    dsl: StrategyDSL,
    pos: _Trailable,
    values: Values,
    atr_id: str | None,
    i: int,
    tick: Decimal,
) -> None:
    """Move the stop toward the price after bar i, never away from it (trailing stop).

    Called only after bar i's stop and target check, so the new level is first tested on bar
    i+1: the bar's own high is never used to raise a stop that the same bar's low then hits
    (no look-ahead inside a bar). Long: best high so far minus the trail distance. Short: best
    low so far plus it. Percent is taken from that best price; ATR uses the ATR at bar i."""
    trail = dsl.risk.trailing_stop
    if not trail.enabled or trail.method is None or trail.value is None:
        return
    long_pos = pos.side != "SHORT"
    best = pos.max_high if long_pos else pos.min_low
    if trail.method == "percent":
        distance = best * trail.value / HUNDRED
    else:
        if atr_id is None:
            raise SimulationError("an ATR trailing stop needs an ATR indicator in the strategy")
        atr = values[atr_id]["value"][i]
        if atr is None:
            return  # ATR warm-up: the stop stays where it is
        distance = trail.value * atr
    if long_pos:
        level = _tick_up(best - distance, tick)
        if level > pos.stop:
            pos.stop, pos.trailed = level, True
    else:
        level = _tick_down(best + distance, tick)
        if level < pos.stop:
            pos.stop, pos.trailed = level, True


def _stop_label(pos: _Open) -> str:
    """As `stop_reason`, plus the stop that a partial exit moved to the entry price (D111)."""
    if pos.stop_at_entry and not pos.trailed:
        return STOP_AT_ENTRY_HIT
    return stop_reason(pos)


def _attach_steps(
    book: _Book,
    result: SimResult,
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    bar: Bar,
    config: SimConfig,
    day: date,
    instrument_id: str,
) -> None:
    """Number the position just opened and plan its partial exits from the entry fill."""
    pos, partial = book.pos, dsl.risk.partial_exits
    if pos is None or partial is None:
        return
    book.positions += 1
    pos.position = book.positions
    steps, skipped = plan_steps(
        partial,
        values,
        atr_id,
        signal_index,
        fill=pos.entry_price,
        stop=pos.stop,
        target=pos.target,
        qty=pos.qty,
        lot=lot_for(config, day, instrument_id),
        long_position=pos.side != "SHORT",
        tick=config.tick_size,
    )
    pos.steps = steps
    for reason in skipped:
        result.skipped.append(Skip(bar.ts, f"PARTIAL_EXIT: position {pos.position}: {reason}"))


def _take_steps(
    book: _Book,
    pos: _Open,
    dsl: StrategyDSL,
    bar: Bar,
    bar_open: Decimal,
    high: Decimal,
    low: Decimal,
) -> None:
    """Fill every pending step this bar reached, nearest first. A step is a limit order like a
    target: it fills at its level, or at the open when the bar opens beyond it. Called only when
    the stop was NOT touched on this bar (the stop wins a shared bar). After the first fill the
    stop may move to the entry price; like a trailed stop it is first tested on the next bar."""
    long_pos = pos.side != "SHORT"
    filled = False
    while pos.steps and touched(pos.steps[0], long_position=long_pos, high=high, low=low):
        step = pos.steps.pop(0)
        price = exit_fill(TARGET, long_position=long_pos, level=step.level, bar_price=bar_open)
        book.reduce(bar, step.qty, price.price, step_reason(step.number))
        filled = True
    partial = dsl.risk.partial_exits
    if filled and partial is not None and partial.move_stop_to_entry and not pos.stop_at_entry:
        better = pos.entry_price > pos.stop if long_pos else pos.entry_price < pos.stop
        if better:  # never loosens a stop the trailing stop already moved past the entry
            pos.stop, pos.trailed, pos.stop_at_entry = pos.entry_price, False, True


def time_exit_due(dsl: StrategyDSL, next_bar_ts: datetime) -> bool:
    """True when the next bar starts at or after the strategy's exit time (IST)."""
    exit_time = dsl.context.exit_time
    if exit_time is None:
        return False
    return to_ist(next_bar_ts).time() >= time.fromisoformat(exit_time)


def atr_indicator_id(dsl: StrategyDSL) -> str | None:
    return next((ind.id for ind in dsl.indicators if ind.type == "ATR"), None)


def _distance(method: str, value: Decimal, fill: Decimal, atr: Decimal | None) -> Decimal:
    if method == "percent":
        return fill * value / HUNDRED
    if method == "points":
        return value
    if atr is None:  # callers check ATR availability first
        raise RuntimeError("ATR distance needs an ATR value")
    return value * atr


def _margin_for(
    cfg: SimConfig, fill: Decimal, qty: int, side: str, spot: Decimal | None
) -> Decimal:
    if cfg.margin_model is None:
        return ZERO
    und = None if spot is None else spot * qty
    return order_margin(
        cfg.margin_model,
        fill * qty,
        cfg.underlying,
        segment=cfg.segment,
        side=side,
        underlying_notional=und,
    )


def lot_for(cfg: SimConfig, trade_date: date | None, instrument_id: str) -> int:
    """Lot of the traded contract on the trade date. Without a lot history, the configured lot."""
    if cfg.lot_on is None or trade_date is None:
        return cfg.lot_size
    return cfg.lot_on(trade_date, instrument_id)


def rolled_quantity(cfg: SimConfig, qty: int, trade_date: date, from_id: str, to_id: str) -> int:
    """A roll keeps the number of lots; the quantity follows the new contract's lot (D69)."""
    if cfg.lot_on is None:
        return qty
    old_lot = cfg.lot_on(trade_date, from_id)
    new_lot = cfg.lot_on(trade_date, to_id)
    lots, rest = divmod(qty, old_lot)
    if rest:
        raise ValueError(f"LOT_SIZE: {qty} is not a multiple of the old lot {old_lot}")
    return lots * new_lot


def plan_entry(
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    fill: Decimal,
    cash: Decimal,
    cfg: SimConfig,
    *,
    side: str = "LONG",
    trade_date: date | None = None,
    instrument_id: str = "",
    spot: Decimal | None = None,
) -> tuple[Plan | None, str]:
    """Stop, target, and quantity for an entry filled at `fill`. Returns (plan, "") or
    (None, reason)."""
    if (
        side != "LONG"
        or cfg.margin_model is not None
        or cfg.lots_override is not None
        or cfg.lot_on is not None
    ):
        return _plan_extended(
            dsl,
            values,
            atr_id,
            signal_index,
            fill,
            cash,
            cfg,
            side=side,
            trade_date=trade_date,
            instrument_id=instrument_id,
            spot=spot,
        )
    risk = dsl.risk
    methods: set[str] = {risk.stop_loss.method}
    if risk.target is not None:
        methods.add(risk.target.method)
    atr: Decimal | None = None
    if "atr" in methods:
        if atr_id is None:
            raise SimulationError("an ATR stop or target needs an ATR indicator in the strategy")
        atr = values[atr_id]["value"][signal_index]
        if atr is None:
            return None, "ATR warm-up: not enough bars for the ATR stop"

    tick = cfg.tick_size
    stop = _tick_up(fill - _distance(risk.stop_loss.method, risk.stop_loss.value, fill, atr), tick)
    per_unit = fill - stop
    if per_unit <= 0:
        return None, "invalid stop distance"

    target: Decimal | None = None
    if risk.target is not None:
        if risk.target.method == "rr":
            target_dist = risk.target.value * per_unit
        else:
            target_dist = _distance(risk.target.method, risk.target.value, fill, atr)
        target = _tick_up(fill + target_dist, tick)

    sizing = risk.position_sizing
    if sizing.method == "fixed_qty":
        qty = _floor(sizing.value)
    elif sizing.method == "percent_capital":
        qty = _floor(cash * sizing.value / HUNDRED / fill)
    else:  # risk_per_trade: percent of cash risked between fill and stop
        qty = _floor(cash * sizing.value / HUNDRED / per_unit)
    if risk.max_risk_per_trade is not None:
        qty = min(qty, _floor(risk.max_risk_per_trade / per_unit))
    qty = min(qty, _floor(cash / fill))  # cash-only: no leverage
    lot = cfg.lot_size
    qty -= qty % lot
    while qty > 0 and qty * fill + cfg.cost_model.leg("BUY", qty * fill).total > cash:
        qty -= lot  # leave room for the buy-side costs
    if qty <= 0:
        return None, "size below one lot or insufficient cash"
    return Plan(qty=qty, stop=stop, target=target), ""


def _plan_extended(
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    fill: Decimal,
    cash: Decimal,
    cfg: SimConfig,
    *,
    side: str,
    trade_date: date | None,
    instrument_id: str = "",
    spot: Decimal | None = None,
) -> tuple[Plan | None, str]:
    """Sizing for shorts, margin, a lot-size history, or an explicit lot count. Equity longs do not
    use this."""
    risk = dsl.risk
    methods: set[str] = {risk.stop_loss.method}
    if risk.target is not None:
        methods.add(risk.target.method)
    atr: Decimal | None = None
    if "atr" in methods:
        if atr_id is None:
            raise SimulationError("an ATR stop or target needs an ATR indicator in the strategy")
        atr = values[atr_id]["value"][signal_index]
        if atr is None:
            return None, "ATR warm-up: not enough bars for the ATR stop"
    tick = cfg.tick_size
    distance = _distance(risk.stop_loss.method, risk.stop_loss.value, fill, atr)
    if side == "SHORT":
        stop = _tick_down(fill + distance, tick)
        per_unit = stop - fill
        entry_side: Side = "SELL"
    else:
        stop = _tick_up(fill - distance, tick)
        per_unit = fill - stop
        entry_side = "BUY"
    if per_unit <= 0:
        return None, "invalid stop distance"
    target: Decimal | None = None
    if risk.target is not None:
        if risk.target.method == "rr":
            target_dist = risk.target.value * per_unit
        else:
            target_dist = _distance(risk.target.method, risk.target.value, fill, atr)
        target = (
            _tick_down(fill - target_dist, tick)
            if side == "SHORT"
            else _tick_up(fill + target_dist, tick)
        )
    lot = lot_for(cfg, trade_date, instrument_id)
    if lot <= 0:
        return None, "LOT_SIZE: lot size is not known"
    sizing = risk.position_sizing
    if cfg.lots_override is not None:
        try:
            qty = qty_from_lots(cfg.lots_override, lot)
        except ValueError as exc:
            return None, f"LOT_SIZE: {exc}"
    elif sizing.method == "fixed_qty":
        qty = _floor(sizing.value)
        if qty <= 0 or qty % lot != 0:
            return None, "LOT_SIZE: quantity is not a multiple of the lot size"
    elif sizing.method == "percent_capital" and cfg.margin_model is not None:
        try:
            per_lot = _margin_for(cfg, fill, lot, side, spot)
        except ValueError as exc:
            return None, f"MARGIN: {exc}"
        if per_lot <= 0:
            return None, "MARGIN: margin percent is zero"
        qty = _floor(cash * sizing.value / HUNDRED / per_lot) * lot
    elif sizing.method == "percent_capital":
        qty = _floor(cash * sizing.value / HUNDRED / fill)
        qty -= qty % lot
    else:
        qty = _floor(cash * sizing.value / HUNDRED / per_unit)
        qty -= qty % lot
    if risk.max_risk_per_trade is not None and cfg.lots_override is None:
        capped = _floor(risk.max_risk_per_trade / per_unit)
        qty = min(qty, capped - capped % lot)
    if cfg.margin_model is not None:
        if qty <= 0:
            return None, "size below one lot or insufficient cash"
        try:
            required = _margin_for(cfg, fill, qty, side, spot)
        except ValueError as exc:
            return None, f"MARGIN: {exc}"
        if cash < required + cfg.cost_model.leg(entry_side, qty * fill).total:
            return None, "MARGIN: free cash is below required margin"
    else:
        qty = min(qty, _floor(cash / fill))
        qty -= qty % lot
        while qty > 0 and qty * fill + cfg.cost_model.leg(entry_side, qty * fill).total > cash:
            qty -= lot
        if qty <= 0:
            return None, "size below one lot or insufficient cash"
    return Plan(qty=qty, stop=stop, target=target), ""


def loss_limit_hit(dsl: StrategyDSL, realized_today: Decimal) -> bool:
    limit = dsl.risk.max_daily_loss
    return limit is not None and realized_today <= -limit


def simulate(
    dsl: StrategyDSL,
    bars: Sequence[Bar],
    config: SimConfig,
    start_ts: datetime | None = None,
) -> SimResult:
    """Replay `bars` bar by bar and return trades, equity, costs, and skipped entries.
    Deterministic.

    Bars before `start_ts` only warm up indicators: no order is filled and no equity point is
    recorded before the first bar at or after `start_ts`. An MIS position is squared off on the
    last bar of each IST day. An NRML position (futures) is held until a signal exit, a roll, or
    expiry.
    """
    if not bars:
        raise SimulationError("no bars to simulate")
    if dsl.options is not None:
        raise SimulationError("a multi-leg strategy is replayed by simulate_multileg (docs/28)")
    values = prepare(dsl, bars)
    atr_id = atr_indicator_id(dsl)
    n = len(bars)
    first = next((i for i, b in enumerate(bars) if start_ts is None or b.ts >= start_ts), n)
    if first == n:
        raise SimulationError("no bars in the requested range")
    days = [to_ist(b.ts).date() for b in bars]
    book = _Book(config.initial_capital, config.cost_model)
    result = SimResult()
    pending: str | None = None  # "ENTER", "ENTER_SHORT", or "EXIT", decided on the previous bar
    pending_reason = RULE_EXIT
    pending_signal = -1
    pending_leg = None
    blocked_days: set[date] = set()
    watch: BreakoutWatch | None = None
    if dsl.premium_breakout is not None:
        if config.option_pricer is None:
            raise SimulationError("a premium breakout needs an option pricer")
        watch = BreakoutWatch(dsl.premium_breakout, config.option_pricer, dsl.context.timeframe)

    for i, bar in enumerate(bars):
        day = days[i]
        last_of_day = i + 1 == n or days[i + 1] != day
        und_open, und_high, und_low, und_close = raw_ohlc(bar, config)
        quote = config.quotes.get(bar.ts) if config.quotes is not None else None
        active_leg: OptionContract | None = None
        pricer = config.option_pricer
        if pricer is not None:
            if book.pos is not None and book.pos.option_leg is not None:
                active_leg = book.pos.option_leg
            elif pending in ("ENTER", "ENTER_SHORT"):
                active_leg = pending_leg
        expiry: date | None
        premium: tuple[Decimal, Decimal, Decimal, Decimal] | None = None
        if active_leg is not None and pricer is not None:
            try:
                premium = pricer.ohlc(und_open, und_high, und_low, und_close, bar.ts, active_leg)
            except LiveDataGap as gap:
                # Real premiums only (D108): the model pricer never raises this. A held position
                # with no stored premium stops the run; an entry with none is not taken.
                if book.pos is not None:
                    raise
                result.skipped.append(Skip(bar.ts, f"REAL_PREMIUM: {gap}; entry not taken"))
                pending = None
                pending_leg = None
                active_leg = None
        if premium is not None and active_leg is not None:
            raw_open, raw_high, raw_low, raw_close = premium
            expiry = active_leg.expiry
        else:
            raw_open, raw_high, raw_low, raw_close = und_open, und_high, und_low, und_close
            expiry = (
                quote.expiry
                if quote is not None and quote.expiry is not None
                else config.expiry_date
            )

        # 1. Orders decided on bar i-1 fill at the open of bar i. An exit beats a roll on the
        # same open.
        if pending == "EXIT" and book.pos is not None:
            _close_open(book, bar, raw_open, config, pending_reason)
        elif pending in ("ENTER", "ENTER_SHORT") and book.pos is None:
            if entry_blocked(day, expiry, config.no_entry_days_before_expiry):
                result.skipped.append(Skip(bar.ts, "EXPIRY: no new entries this close to expiry"))
            else:
                _try_open(
                    book,
                    result,
                    dsl,
                    values,
                    atr_id,
                    bar,
                    i,
                    pending_signal,
                    raw_open,
                    config,
                    "SHORT" if pending == "ENTER_SHORT" else "LONG",
                    day,
                    active_leg.symbol
                    if active_leg is not None
                    else (quote.instrument_id if quote is not None else ""),
                    spot=und_open,
                    option_leg=active_leg,
                )
        elif (
            book.pos is not None
            and book.pos.entry_index < i
            and quote is not None
            and quote.roll_from_id
            and quote.roll_from_open is not None
            and quote.roll_to_open is not None
        ):
            _roll(book, result, dsl, values, atr_id, bar, i, quote, config)
        pending = None
        pending_leg = None
        # Held during bar i: filled at this bar's open (entry) or carried in from earlier bars.
        held = book.pos is not None

        # 2. Stop and target on bars after the fill bar (conservative: stop first on a shared bar).
        pos = book.pos
        if pos is not None and pos.entry_index < i:
            pos.min_low = min(pos.min_low, raw_low)
            pos.max_high = max(pos.max_high, raw_high)
            long_pos = pos.side != "SHORT"
            stop_hit = (raw_low <= pos.stop) if long_pos else (raw_high >= pos.stop)
            target_hit = pos.target is not None and (
                (raw_high >= pos.target) if long_pos else (raw_low <= pos.target)
            )
            fill: ExitFill | None = None
            if pos.steps and not stop_hit:
                _take_steps(book, pos, dsl, bar, raw_open, raw_high, raw_low)
            if stop_hit:
                fill = exit_fill(STOP, long_position=long_pos, level=pos.stop, bar_price=raw_open)
                reason = exit_reason(_stop_label(pos), fill.gap_through)
            elif target_hit and pos.target is not None:
                fill = exit_fill(
                    TARGET, long_position=long_pos, level=pos.target, bar_price=raw_open
                )
                reason = "target hit"
            if fill is not None:
                if long_pos:
                    book.sell(bar, fill.price, reason)
                else:
                    book.cover(bar, fill.price, reason)
            else:
                ratchet_stop(dsl, pos, values, atr_id, i, config.tick_size)

        # 3. Expiry, then MIS square-off. Equity (MIS, no expiry) only takes the second branch.
        if book.pos is not None and expiry is not None and day == expiry and last_of_day:
            if active_leg is not None:
                settle = settlement(active_leg.right, active_leg.strike, und_close)
                _close_open(book, bar, settle, config, "EXPIRY", intrinsic=settle * book.pos.qty)
            else:
                _close_open(book, bar, raw_close, config, "EXPIRY")
        if book.pos is not None and last_of_day and config.product == "MIS":
            if book.pos.side == "SHORT":
                book.cover(bar, buy_fill(raw_close, config), "MIS square-off at session end")
            else:
                book.sell(bar, sell_fill(raw_close, config), "MIS square-off at session end")

        # 4. Mark to market at the bar close (inside the requested range only).
        if i >= first:
            if held or book.pos is not None:
                result.bars_in_position += 1
            result.equity.append((bar.ts, book.equity(raw_close)))

        # 5. Decide for bar i+1 using bar i only.
        if (config.daily_bars or not last_of_day) and i + 1 < n and i + 1 >= first:
            # The time exit applies inside a day only; daily bars have no time of day.
            timed_out = days[i + 1] == day and time_exit_due(dsl, bars[i + 1].ts)
            breakout_leg: OptionContract | None = None
            if watch is not None:
                # The premium decides the entry (D157); `entry` and `exit` are not read.
                seen = watch.step(
                    bar.ts,
                    day,
                    und_close,
                    may_enter=book.pos is None and not timed_out and in_session(dsl, bar.ts),
                )
                breakout_leg = seen.leg
                if seen.skip is not None:
                    result.skipped.append(Skip(bar.ts, seen.skip))
            if book.pos is None:
                if watch is not None:
                    long_ok, short_ok = breakout_leg is not None, False
                else:
                    long_ok = not timed_out and entry_allowed(dsl, bars, values, i)
                    short_ok = not timed_out and short_entry_allowed(dsl, bars, values, i)
                if long_ok and short_ok:
                    result.skipped.append(
                        Skip(bar.ts, "entry and short entry both true; neither taken")
                    )
                elif long_ok or short_ok:
                    if loss_limit_hit(dsl, book.realized.get(day, ZERO)):
                        if day not in blocked_days:
                            blocked_days.add(day)
                            result.skipped.append(
                                Skip(bar.ts, "max daily loss reached; no new entries today")
                            )
                    else:
                        chosen = (
                            breakout_leg
                            if watch is not None
                            else config.option_pricer.select(und_close, day)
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
                            result.skipped.append(
                                Skip(bar.ts, "EXPIRY: no new entries this close to expiry")
                            )
                        else:
                            pending, pending_signal = ("ENTER_SHORT" if short_ok else "ENTER"), i
                            pending_leg = chosen
            elif watch is None and book.pos.side == "SHORT" and short_exit_met(dsl, values, i):
                pending, pending_reason = "EXIT", RULE_EXIT
            elif watch is None and book.pos.side != "SHORT" and exit_met(dsl, values, i):
                pending, pending_reason = "EXIT", RULE_EXIT
            elif timed_out:
                pending, pending_reason = "EXIT", TIME_EXIT

    if book.pos is not None and config.product == "MIS":
        raise RuntimeError("simulation ended with an open position")
    result.trades = book.trades
    result.turnover = book.turnover
    if watch is not None:
        result.breakout_days = [d for d in watch.days if d.reference_ts is not None]
    return result


def _close_open(
    book: _Book,
    bar: Bar,
    raw_price: Decimal,
    config: SimConfig,
    reason: str,
    *,
    intrinsic: Decimal | None = None,
) -> None:
    pos = book.pos
    if pos is None:
        return
    if pos.side == "SHORT":
        book.cover(bar, buy_fill(raw_price, config), reason)
    else:
        book.sell(bar, sell_fill(raw_price, config), reason, intrinsic=intrinsic)


def _try_open(
    book: _Book,
    result: SimResult,
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    bar: Bar,
    index: int,
    signal_index: int,
    raw_open: Decimal,
    config: SimConfig,
    side: str,
    day: date,
    instrument_id: str,
    spot: Decimal | None = None,
    option_leg: OptionContract | None = None,
) -> None:
    fill = sell_fill(raw_open, config) if side == "SHORT" else buy_fill(raw_open, config)
    plan, reason = plan_entry(
        dsl,
        values,
        atr_id,
        signal_index,
        fill,
        book.cash,
        config,
        side=side,
        trade_date=day,
        instrument_id=instrument_id,
        spot=spot,
    )
    if plan is None:
        result.skipped.append(Skip(bar.ts, reason))
        return
    margin = ZERO
    if config.margin_model is not None:
        try:
            margin = _margin_for(config, fill, plan.qty, side, spot)
        except ValueError as exc:
            result.skipped.append(Skip(bar.ts, f"MARGIN: {exc}"))
            return
        entry_side: Side = "SELL" if side == "SHORT" else "BUY"
        if book.cash < margin + config.cost_model.leg(entry_side, plan.qty * fill).total:
            result.skipped.append(Skip(bar.ts, "MARGIN: free cash is below required margin"))
            return
    if side == "SHORT":
        book.open_short(
            bar,
            index,
            plan.qty,
            fill,
            plan.stop,
            plan.target,
            margin=margin,
            instrument_id=instrument_id,
        )
    elif margin > 0:
        book.open_margin(
            bar,
            index,
            plan.qty,
            fill,
            plan.stop,
            plan.target,
            margin=margin,
            instrument_id=instrument_id,
        )
    else:
        book.buy(bar, index, plan.qty, fill, plan.stop, plan.target, instrument_id)
    if book.pos is not None:
        book.pos.option_leg = option_leg
        if dsl.risk.partial_exits is not None:
            _attach_steps(
                book, result, dsl, values, atr_id, signal_index, bar, config, day, instrument_id
            )


def _roll(
    book: _Book,
    result: SimResult,
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    bar: Bar,
    index: int,
    quote: RawQuote,
    config: SimConfig,
) -> None:
    """Close the old contract and open the new one at the same open. Both legs are costed."""
    pos = book.pos
    if pos is None or quote.roll_from_open is None or quote.roll_to_open is None:
        return
    if dsl.risk.partial_exits is not None:
        raise SimulationError(
            "partial exits are not supported across a futures rollover; use a specific contract"
        )
    side = pos.side
    try:
        qty = rolled_quantity(
            config, pos.qty, to_ist(bar.ts).date(), pos.instrument_id, quote.instrument_id
        )
    except ValueError as exc:
        result.skipped.append(Skip(bar.ts, str(exc)))
        return
    if side == "SHORT":
        book.cover(bar, buy_fill(quote.roll_from_open, config), "ROLLOVER")
        fill = sell_fill(quote.roll_to_open, config)
    else:
        book.sell(bar, sell_fill(quote.roll_from_open, config), "ROLLOVER")
        fill = buy_fill(quote.roll_to_open, config)
    levels = stop_and_target(dsl, values, atr_id, index, fill, config, side)
    if isinstance(levels, str):
        result.skipped.append(Skip(bar.ts, levels))
        return
    stop, target = levels
    margin = ZERO
    entry_side: Side = "SELL" if side == "SHORT" else "BUY"
    if config.margin_model is not None:
        margin = config.margin_model.required(qty * fill, config.underlying)
        if book.cash < margin + config.cost_model.leg(entry_side, qty * fill).total:
            result.skipped.append(
                Skip(
                    bar.ts, "MARGIN: rollover close filled; reopen skipped, free cash below margin"
                )
            )
            return
    if side == "SHORT":
        book.open_short(
            bar,
            index,
            qty,
            fill,
            stop,
            target,
            margin=margin,
            instrument_id=quote.instrument_id,
        )
    elif margin > 0:
        book.open_margin(
            bar,
            index,
            qty,
            fill,
            stop,
            target,
            margin=margin,
            instrument_id=quote.instrument_id,
        )
    else:
        book.buy(bar, index, qty, fill, stop, target, quote.instrument_id)


def stop_and_target(
    dsl: StrategyDSL,
    values: Values,
    atr_id: str | None,
    signal_index: int,
    fill: Decimal,
    cfg: SimConfig,
    side: str,
) -> tuple[Decimal, Decimal | None] | str:
    """Stop and target only. A roll reopens the same quantity, so sizing is not repeated."""
    risk = dsl.risk
    methods: set[str] = {risk.stop_loss.method}
    if risk.target is not None:
        methods.add(risk.target.method)
    atr: Decimal | None = None
    if "atr" in methods:
        if atr_id is None:
            raise SimulationError("an ATR stop or target needs an ATR indicator in the strategy")
        atr = values[atr_id]["value"][signal_index]
        if atr is None:
            return "ATR warm-up: not enough bars for the ATR stop"
    tick = cfg.tick_size
    distance = _distance(risk.stop_loss.method, risk.stop_loss.value, fill, atr)
    if side == "SHORT":
        stop = _tick_down(fill + distance, tick)
        per_unit = stop - fill
    else:
        stop = _tick_up(fill - distance, tick)
        per_unit = fill - stop
    if per_unit <= 0:
        return "invalid stop distance"
    target: Decimal | None = None
    if risk.target is not None:
        if risk.target.method == "rr":
            target_dist = risk.target.value * per_unit
        else:
            target_dist = _distance(risk.target.method, risk.target.value, fill, atr)
        target = (
            _tick_down(fill - target_dist, tick)
            if side == "SHORT"
            else _tick_up(fill + target_dist, tick)
        )
    return stop, target
