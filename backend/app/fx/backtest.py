"""Event-replay backtest for a Forex pair (docs/17 P2.4 and P2.5). Pure: no database access.

It reuses the strategy rule engine and follows the same replay contract as the Indian simulator:
- A decision at bar i uses only values at bars <= i.
- An order decided at bar i fills at the OPEN of bar i+1.
- Stop and target are checked only on bars after the fill bar; if both are touched on one bar
  the stop is assumed to fill first.

What is different for Forex:
- Bars hold the mid price and a spread. A buy fills at the ask (mid + half the spread) and a
  sell at the bid. A long's stop and target are tested against the bid, a short's against the ask.
- Sizes are lots (0.01 step). The account can use leverage; an entry is refused when its margin
  is more than the free equity, and a position is closed when equity falls below the stop-out
  share of its margin.
- The market runs 24 hours, so nothing is squared off daily. A position is held over the
  weekend unless `flatten_before_weekend` is set; a Monday open beyond the stop fills at that
  open (gap through).
- Profit is made in the quote currency and converted to the account currency at the rates of
  the bar it is realised on. Commission and swap are charged on top; spread and slippage are
  inside the fill prices and reported beside them.

Sizing from the strategy rules: `fixed_qty` is lots; `percent_capital` is the position's value
as a percent of equity (100 is unleveraged); `risk_per_trade` is the percent of equity lost if
the stop is hit. `max_risk_per_trade` and `max_daily_loss` are account-currency amounts; the
day is the Forex trading day (17:00 New York to 17:00).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

from app.backtest.exit_fill import STOP, TARGET, exit_fill, exit_reason
from app.backtest.simulator import (
    RULE_EXIT,
    STOP_HIT,
    TIME_EXIT,
    SimulationError,
    atr_indicator_id,
    loss_limit_hit,
    ratchet_stop,
    stop_reason,
    time_exit_due,
)
from app.core.errors import ValidationError
from app.fx import sessions as fx_sessions
from app.fx.broker import BrokerTerms
from app.fx.costs import FxCostModel, spread_for, spread_refusal, swap_nights
from app.fx.math import BUY, SELL, PairTerms, Rates, convert, round_lots, units
from app.strategies.dsl import StrategyDSL
from app.strategies.engine import (
    Bar,
    Values,
    entry_allowed,
    exit_met,
    prepare,
    short_entry_allowed,
    short_exit_met,
)

ZERO = Decimal("0")
HUNDRED = Decimal("100")
LONG, SHORT = "LONG", "SHORT"
TARGET_HIT = "target hit"
WEEKEND_FLAT = "closed before the weekend"
STOP_OUT = "stop out: equity below the margin level"
END_OF_TEST = "end of test"

RatesAt = Callable[[datetime], Rates]


@dataclass(frozen=True)
class FxBar:
    ts: datetime  # bar open time, UTC-aware
    open: Decimal  # mid prices
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    spread: Decimal | None  # ask minus bid, price units


@dataclass(frozen=True)
class FxSimConfig:
    terms: PairTerms
    account_ccy: str
    initial_capital: Decimal
    cost_model: FxCostModel
    typical_spread_pips: Decimal
    tick: Decimal
    interval: timedelta
    leverage: Decimal = Decimal("30")
    max_lots: Decimal | None = None
    flatten_before_weekend: bool = False
    stop_out_level: Decimal = Decimal("0.5")
    # A broker symbol (D130): profit, swap and sizes follow its own calculation and swap modes,
    # and a bar without a spread is refused. None for the built-in sample pairs.
    broker: BrokerTerms | None = None

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValidationError("initial_capital must be positive")
        if self.leverage < 1:
            raise ValidationError("leverage must be at least 1")
        if not ZERO <= self.stop_out_level <= 1:
            raise ValidationError("stop_out_level must be between 0 and 1")
        if self.max_lots is not None and self.max_lots <= 0:
            raise ValidationError("max_lots must be more than 0")


@dataclass
class _Position:
    side: str
    lots: Decimal
    size: Decimal  # units of the base currency
    entry_price: Decimal
    entry_ts: datetime
    entry_index: int
    entry_spread: Decimal
    entry_commission: Decimal
    margin: Decimal
    stop: Decimal
    target: Decimal | None
    max_high: Decimal
    min_low: Decimal
    trailed: bool = False
    worst: Decimal = ZERO  # most adverse excursion, account currency (<= 0)
    best: Decimal = ZERO  # most favourable excursion, account currency (>= 0)


@dataclass(frozen=True)
class FxTrade:
    side: str
    lots: Decimal
    units: int
    entry_ts: datetime
    entry_price: Decimal
    exit_ts: datetime
    exit_price: Decimal
    exit_reason: str
    gross_pnl: Decimal  # on the fill prices, so spread and slippage are already inside it
    commission: Decimal
    swap: Decimal  # negative is a credit
    nights: int
    spread_cost: Decimal  # informational: what the spread took out of gross_pnl
    slippage_cost: Decimal  # informational
    pips: Decimal
    margin: Decimal
    mae: Decimal
    mfe: Decimal

    @property
    def costs(self) -> Decimal:
        """Charged on top of the fill prices."""
        return self.commission + self.swap

    @property
    def net_pnl(self) -> Decimal:
        return self.gross_pnl - self.costs


@dataclass(frozen=True)
class Skip:
    ts: datetime
    reason: str


@dataclass
class FxSimResult:
    trades: list[FxTrade] = field(default_factory=list)
    equity: list[tuple[datetime, Decimal]] = field(default_factory=list)
    bars_in_position: int = 0
    turnover: Decimal = ZERO  # traded value in the account currency, both legs
    skipped: list[Skip] = field(default_factory=list)
    stopped_out: bool = False

    @property
    def final_equity(self) -> Decimal:
        return self.equity[-1][1]


@dataclass(frozen=True)
class _Pending:
    kind: str  # "ENTER" or "EXIT"
    side: str
    reason: str
    signal_index: int


def _up(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_CEILING) * tick


def _down(value: Decimal, tick: Decimal) -> Decimal:
    return (value / tick).to_integral_value(rounding=ROUND_FLOOR) * tick


def last_bar_of_week(ts: datetime, interval: timedelta) -> bool:
    """True when the market closes for the weekend before this bar's span ends. It uses the
    calendar only, never a later bar."""
    return fx_sessions.is_open(ts) and fx_sessions.next_change(ts) <= ts + interval


def in_market_sessions(dsl: StrategyDSL, ts: datetime) -> bool:
    wanted = dsl.context.market_sessions
    if not wanted:
        return True
    return any(name in wanted for name in fx_sessions.active_sessions(ts))


class _Run:
    def __init__(
        self,
        dsl: StrategyDSL,
        bars: Sequence[FxBar],
        cfg: FxSimConfig,
        rates_at: RatesAt,
        values: Values,
    ) -> None:
        self.dsl, self.bars, self.cfg, self.rates_at, self.values = dsl, bars, cfg, rates_at, values
        self.atr_id = atr_indicator_id(dsl)
        self.cash = cfg.initial_capital  # realised equity
        self.pos: _Position | None = None
        self.result = FxSimResult()
        self.realized: dict[date, Decimal] = {}

    # ---------------------------------------------------------------- prices and money

    def spread(self, bar: FxBar) -> Decimal:
        if self.cfg.broker is not None:
            # A broker run never makes a spread up: no stored spread, no run (D130).
            if bar.spread is None:
                raise SimulationError(
                    f"the bar at {bar.ts.isoformat()} has no stored spread; "
                    "a broker symbol is not backtested with an assumed spread"
                )
            return bar.spread
        return spread_for(
            self.cfg.cost_model, self.cfg.terms, bar.spread, self.cfg.typical_spread_pips
        )

    def rates(self, bar: FxBar, mid: Decimal, when: datetime | None = None) -> Rates:
        """Sample pairs: the other pairs' rates at the bar, plus this pair's own mid. Broker
        symbols: only stored broker bars known at `when` (default: the bar's open time)."""
        if self.cfg.broker is not None:
            return self.rates_at(bar.ts if when is None else when)
        return {**self.rates_at(bar.ts), self.cfg.terms.symbol: mid}

    def money_in(
        self, amount: Decimal, ccy: str, bar: FxBar, mid: Decimal, when: datetime | None = None
    ) -> Decimal:
        return convert(amount, ccy, self.cfg.account_ccy, self.rates(bar, mid, when))

    def to_account(
        self, amount_quote: Decimal, bar: FxBar, mid: Decimal, when: datetime | None = None
    ) -> Decimal:
        terms = self.cfg.terms
        return convert(amount_quote, terms.quote, self.cfg.account_ccy, self.rates(bar, mid, when))

    def move_value(
        self,
        move: Decimal,
        pos: _Position,
        bar: FxBar,
        mid: Decimal,
        when: datetime | None = None,
    ) -> Decimal:
        """Account-currency value of a price `move` held by `pos` (for a broker symbol: by its
        calculation mode)."""
        broker = self.cfg.broker
        if broker is None:
            return self.to_account(move * pos.size, bar, mid, when)
        amount, ccy = broker.profit(move, pos.lots)
        return self.money_in(amount, ccy, bar, mid, when)

    def slip(self) -> Decimal:
        return self.cfg.cost_model.slippage_pips * self.cfg.terms.pip_size

    def side_price(self, pos_side: str, mid: Decimal, spread: Decimal) -> Decimal:
        """The price a position of this side can be closed at: bid for a long, ask for a short."""
        return mid - spread / 2 if pos_side == LONG else mid + spread / 2

    def unrealized(
        self, pos: _Position, bar: FxBar, mid: Decimal, at: Decimal, when: datetime | None = None
    ) -> Decimal:
        move = at - pos.entry_price if pos.side == LONG else pos.entry_price - at
        return self.move_value(move, pos, bar, mid, when)

    def accrued_swap(
        self, pos: _Position, bar: FxBar, mid: Decimal, until: datetime
    ) -> tuple[Decimal, int]:
        """Swap charged from entry to `until`; negative is a credit. Converted at `until`."""
        nights = swap_nights(pos.entry_ts, until)
        broker = self.cfg.broker
        if broker is not None:
            credit, ccy = broker.swap_credit(
                pos.side == LONG, pos.lots, price=mid, entry_price=pos.entry_price
            )
            if credit == 0 or nights == 0:
                return ZERO, nights
            return self.money_in(-credit * nights, ccy, bar, mid, until), nights
        model = self.cfg.cost_model
        per_night = model.swap_long_pips if pos.side == LONG else model.swap_short_pips
        cost_quote = -per_night * self.cfg.terms.pip_size * pos.size * nights
        return self.to_account(cost_quote, bar, mid), nights

    def equity(self, bar: FxBar, mid: Decimal) -> Decimal:
        pos = self.pos
        if pos is None:
            return self.cash
        at = self.side_price(pos.side, mid, self.spread(bar))
        closes_at = bar.ts + self.cfg.interval
        swap, _ = self.accrued_swap(pos, bar, mid, closes_at)
        return self.cash + self.unrealized(pos, bar, mid, at, closes_at) - swap

    # ---------------------------------------------------------------- entry

    def plan(
        self, side: str, signal_index: int, fill: Decimal, bar: FxBar
    ) -> tuple[Decimal, Decimal, Decimal | None, Decimal] | str:
        """(lots, stop, target, margin) or the reason no position is opened."""
        risk, cfg, terms = self.dsl.risk, self.cfg, self.cfg.terms
        methods = {risk.stop_loss.method} | ({risk.target.method} if risk.target else set())
        atr: Decimal | None = None
        if "atr" in methods:
            if self.atr_id is None:
                raise SimulationError(
                    "an ATR stop or target needs an ATR indicator in the strategy"
                )
            atr = self.values[self.atr_id]["value"][signal_index]
            if atr is None:
                return "ATR warm-up: not enough bars for the ATR stop"

        def distance(method: str, value: Decimal) -> Decimal:
            if method == "percent":
                return fill * value / HUNDRED
            if method == "points":
                return value
            assert atr is not None
            return value * atr

        gap = distance(risk.stop_loss.method, risk.stop_loss.value)
        stop = _up(fill - gap, cfg.tick) if side == LONG else _down(fill + gap, cfg.tick)
        per_unit = fill - stop if side == LONG else stop - fill
        if per_unit <= 0:
            return "invalid stop distance"
        target: Decimal | None = None
        if risk.target is not None:
            reach = (
                risk.target.value * per_unit
                if risk.target.method == "rr"
                else distance(risk.target.method, risk.target.value)
            )
            target = _up(fill + reach, cfg.tick) if side == LONG else _down(fill - reach, cfg.tick)
            if target <= 0:
                return "invalid target"

        equity = self.cash
        broker = cfg.broker
        if broker is None:
            rates = self.rates(bar, fill)
            lot_value = convert(Decimal(terms.contract_size), terms.base, cfg.account_ccy, rates)
            loss_per_lot = convert(
                per_unit * terms.contract_size, terms.quote, cfg.account_ccy, rates
            )
        else:  # one lot's value at the fill, and what a stop-sized move costs, by calc mode
            lot_amount, lot_ccy = broker.notional(fill, Decimal("1"))
            lot_value = self.money_in(lot_amount, lot_ccy, bar, fill)
            loss_amount, loss_ccy = broker.profit(per_unit, Decimal("1"))
            loss_per_lot = self.money_in(loss_amount, loss_ccy, bar, fill)
        sizing = risk.position_sizing
        if sizing.method == "fixed_qty":
            lots = sizing.value
        elif sizing.method == "percent_capital":
            lots = equity * sizing.value / HUNDRED / lot_value
        else:
            lots = equity * sizing.value / HUNDRED / loss_per_lot
        if risk.max_risk_per_trade is not None:
            lots = min(lots, risk.max_risk_per_trade / loss_per_lot)
        if cfg.max_lots is not None:
            lots = min(lots, cfg.max_lots)
        lots = min(lots, equity * cfg.leverage / lot_value)  # margin must fit in the equity
        if broker is None:
            lots = round_lots(lots)
            if lots <= 0:
                return "size below 0.01 lots or not enough equity for the margin"
        else:
            lots = broker.round_lots(lots)
            if lots <= 0:
                return (
                    f"size below the symbol's minimum of {broker.volume_min.normalize():f} lots "
                    "or not enough equity for the margin"
                )
        margin = lots * lot_value / cfg.leverage
        return lots, stop, target, margin

    def commission(self, lots: Decimal, bar: FxBar, mid: Decimal, when: datetime) -> Decimal:
        """One side's commission in the account currency. A broker run with no commission set
        needs no conversion rate for it."""
        model = self.cfg.cost_model
        if self.cfg.broker is not None and model.commission_per_lot == 0:
            return ZERO
        return convert(
            model.commission_per_lot * lots,
            model.commission_currency,
            self.cfg.account_ccy,
            self.rates(bar, mid, when),
        )

    def open(self, pending: _Pending, bar: FxBar, index: int) -> None:
        cfg, terms = self.cfg, self.cfg.terms
        spread = self.spread(bar)
        refused = spread_refusal(cfg.cost_model, terms, spread)
        if refused is not None:
            self.result.skipped.append(Skip(bar.ts, f"entry refused: {refused}"))
            return
        if pending.side == LONG:
            fill = _up(bar.open + spread / 2 + self.slip(), cfg.tick)
        else:
            fill = _down(bar.open - spread / 2 - self.slip(), cfg.tick)
        planned = self.plan(pending.side, pending.signal_index, fill, bar)
        if isinstance(planned, str):
            self.result.skipped.append(Skip(bar.ts, planned))
            return
        lots, stop, target, margin = planned
        size = units(terms, lots)
        commission = self.commission(lots, bar, bar.open, bar.ts)
        self.cash -= commission
        if cfg.broker is None:
            self.result.turnover += self.to_account(size * fill, bar, bar.open)
        else:
            amount, ccy = cfg.broker.notional(fill, lots)
            self.result.turnover += self.money_in(amount, ccy, bar, bar.open, bar.ts)
        self.pos = _Position(
            side=pending.side,
            lots=lots,
            size=size,
            entry_price=fill,
            entry_ts=bar.ts,
            entry_index=index,
            entry_spread=spread,
            entry_commission=commission,
            margin=margin,
            stop=stop,
            target=target,
            max_high=fill,
            min_low=fill,
        )

    # ---------------------------------------------------------------- exit

    def close(
        self, bar: FxBar, at: Decimal, reason: str, when: datetime, *, slipped: bool, mid: Decimal
    ) -> FxTrade:
        pos, cfg, terms = self.pos, self.cfg, self.cfg.terms
        assert pos is not None
        if slipped:
            raw = at - self.slip() if pos.side == LONG else at + self.slip()
            price = _down(raw, cfg.tick) if pos.side == LONG else _up(raw, cfg.tick)
        else:
            price = at
        spread = self.spread(bar)
        gross = self.unrealized(pos, bar, mid, price, when)
        swap, nights = self.accrued_swap(pos, bar, mid, when)
        exit_commission = self.commission(pos.lots, bar, mid, when)
        move = price - pos.entry_price if pos.side == LONG else pos.entry_price - price
        avg_spread = (pos.entry_spread + spread) / 2
        if cfg.broker is None:
            spread_cost = self.to_account(avg_spread * pos.size, bar, mid)
            slippage_cost = self.to_account(
                self.slip() * pos.size * (2 if slipped else 1), bar, mid
            )
            reported_units = int(pos.size)
        else:
            spread_cost = self.move_value(avg_spread, pos, bar, mid, when)
            slippage_cost = self.move_value(
                self.slip() * (2 if slipped else 1), pos, bar, mid, when
            )
            # The trade table stores whole units; a fraction of a unit shows as 1. Lots are exact.
            reported_units = max(1, int(pos.size.to_integral_value(ROUND_HALF_UP)))
        trade = FxTrade(
            side=pos.side,
            lots=pos.lots,
            units=reported_units,
            entry_ts=pos.entry_ts,
            entry_price=pos.entry_price,
            exit_ts=when,
            exit_price=price,
            exit_reason=reason,
            gross_pnl=gross,
            commission=pos.entry_commission + exit_commission,
            swap=swap,
            nights=nights,
            spread_cost=spread_cost,
            slippage_cost=slippage_cost,
            pips=move / terms.pip_size,
            margin=pos.margin,
            mae=min(pos.worst, gross),
            mfe=max(pos.best, gross),
        )
        self.cash += gross - exit_commission - swap  # the entry commission was taken at the open
        if cfg.broker is None:
            self.result.turnover += self.to_account(pos.size * price, bar, mid)
        else:
            amount, ccy = cfg.broker.notional(price, pos.lots)
            self.result.turnover += self.money_in(amount, ccy, bar, mid, when)
        day = fx_sessions.trading_day(when)
        self.realized[day] = self.realized.get(day, ZERO) + trade.net_pnl
        self.result.trades.append(trade)
        self.pos = None
        return trade

    def close_at_market(self, bar: FxBar, mid: Decimal, reason: str, when: datetime) -> None:
        pos = self.pos
        assert pos is not None
        at = self.side_price(pos.side, mid, self.spread(bar))
        self.close(bar, at, reason, when, slipped=True, mid=mid)

    def check_levels(self, bar: FxBar) -> None:
        """Stop first, then target, tested on the bid (long) or the ask (short)."""
        pos = self.pos
        assert pos is not None
        half = self.spread(bar) / 2
        long = pos.side == LONG
        offset = -half if long else half
        bar_open, bar_high, bar_low = bar.open + offset, bar.high + offset, bar.low + offset
        stop_hit = bar_low <= pos.stop if long else bar_high >= pos.stop
        if stop_hit:
            fill = exit_fill(STOP, long_position=long, level=pos.stop, bar_price=bar_open)
            reason = exit_reason(stop_reason(pos), fill.gap_through)
            self.close(bar, fill.price, reason, bar.ts, slipped=True, mid=bar.open)
            return
        if pos.target is not None:
            target_hit = bar_high >= pos.target if long else bar_low <= pos.target
            if target_hit:
                fill = exit_fill(TARGET, long_position=long, level=pos.target, bar_price=bar_open)
                self.close(bar, fill.price, TARGET_HIT, bar.ts, slipped=False, mid=bar.open)

    def track(self, bar: FxBar, index: int) -> None:
        """Excursions, the stop-out test and the trailing stop, after the level check."""
        pos = self.pos
        if pos is None:
            return
        half = self.spread(bar) / 2
        offset = -half if pos.side == LONG else half
        high, low = bar.high + offset, bar.low + offset
        adverse, favourable = (low, high) if pos.side == LONG else (high, low)
        pos.worst = min(pos.worst, self.unrealized(pos, bar, bar.close, adverse))
        pos.best = max(pos.best, self.unrealized(pos, bar, bar.close, favourable))
        if self.cash + self.unrealized(pos, bar, bar.close, adverse) < (
            self.cfg.stop_out_level * pos.margin
        ):
            self.close(bar, adverse, STOP_OUT, bar.ts, slipped=False, mid=bar.close)
            self.result.stopped_out = True
            return
        pos.max_high, pos.min_low = max(pos.max_high, high), min(pos.min_low, low)
        ratchet_stop(self.dsl, pos, self.values, self.atr_id, index, self.cfg.tick)


def simulate_fx(
    dsl: StrategyDSL,
    bars: Sequence[FxBar],
    cfg: FxSimConfig,
    *,
    start_ts: datetime,
    rates_at: RatesAt = lambda _ts: {},
) -> FxSimResult:
    """Replay `bars`. Bars before `start_ts` only warm up the indicators."""
    if dsl.option is not None:
        raise SimulationError("an option selector cannot be used on a Forex pair")
    engine_bars = [Bar(b.ts, b.open, b.high, b.low, b.close, b.volume) for b in bars]
    values = prepare(dsl, engine_bars)
    run = _Run(dsl, bars, cfg, rates_at, values)
    result = run.result
    pending: _Pending | None = None
    last = len(bars) - 1

    for i, bar in enumerate(bars):
        if bar.ts < start_ts:
            continue
        # 1. Fill what was decided at the previous bar's close, at this bar's open.
        if pending is not None:
            if pending.kind == "EXIT" and run.pos is not None:
                run.close_at_market(bar, bar.open, pending.reason, bar.ts)
            elif pending.kind == "ENTER" and run.pos is None:
                run.open(pending, bar, i)
            pending = None

        # 2. Stop and target on bars after the fill bar, then excursions and the trailing stop.
        if run.pos is not None and run.pos.entry_index < i:
            run.check_levels(bar)
        run.track(bar, i)
        if run.pos is not None:
            result.bars_in_position += 1

        # 3. Decisions at this bar's close.
        week_end = cfg.flatten_before_weekend and last_bar_of_week(bar.ts, cfg.interval)
        closes_at = bar.ts + cfg.interval
        if run.pos is not None:
            pos = run.pos
            if i == last:
                run.close_at_market(bar, bar.close, END_OF_TEST, closes_at)
            elif week_end:
                run.close_at_market(bar, bar.close, WEEKEND_FLAT, closes_at)
            elif time_exit_due(dsl, bars[i + 1].ts):
                pending = _Pending("EXIT", pos.side, TIME_EXIT, i)
            elif (exit_met if pos.side == LONG else short_exit_met)(dsl, values, i):
                pending = _Pending("EXIT", pos.side, RULE_EXIT, i)
        elif i < last and not week_end and not result.stopped_out:
            day = fx_sessions.trading_day(bars[i + 1].ts)
            blocked = (
                time_exit_due(dsl, bars[i + 1].ts)
                or loss_limit_hit(dsl, run.realized.get(day, ZERO))
                or not in_market_sessions(dsl, bar.ts)
            )
            if not blocked:
                long_ok = entry_allowed(dsl, engine_bars, values, i)
                short_ok = short_entry_allowed(dsl, engine_bars, values, i)
                if long_ok != short_ok:  # both true on one bar: neither is taken
                    pending = _Pending("ENTER", LONG if long_ok else SHORT, "entry signal", i)

        result.equity.append((bar.ts, run.equity(bar, bar.close)))

    if not result.equity:
        raise SimulationError("no bars at or after the start of the test")
    return result


__all__ = [
    "BUY",
    "SELL",
    "STOP_HIT",
    "FxBar",
    "FxSimConfig",
    "FxSimResult",
    "FxTrade",
    "simulate_fx",
]
