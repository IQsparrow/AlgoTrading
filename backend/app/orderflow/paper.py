"""Paper trades on the order book of a perpetual, in its quote currency (OF-1201, OF-1202).

One desk serves a live paper run and a backtest: it is fed the proven book after every change and
the strategy's answer at the end of every bar. It holds one position at a time, asks the app's own
risk check before each entry, and cannot reach a broker: there is no order here, only a record.

How a fill is assumed:
- A decision at the end of a bar reaches the market `latency_ms` after the feed could make it. It
  takes what then rests on the other side of the book, best price first, and `slippage_ticks` more.
- A stop is a market order that starts when the best price of the closing side reaches it. A target
  is a resting order: it fills at its price once the best price reaches it.
- Fees are charged on both sides. Funding is an assumed cost at each settlement, for either side.
- Without a proven book nothing fills. An entry is then given up; an exit waits.

While a bar is being checked the book's changes wait in line, so the speed of the server never
changes a result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.backtest.simulator import (
    RULE_EXIT,
    TIME_EXIT,
    atr_indicator_id,
    loss_limit_hit,
    ratchet_stop,
    stop_reason,
)
from app.core.errors import ValidationError
from app.orderflow.flow import DAY, HOUR
from app.orderflow.types import InstrumentSpec, Level
from app.paper.risk import (
    RULE_DATA_QUALITY,
    RULE_MAX_DAILY_LOSS,
    RULE_MAX_ORDER_QTY,
    RULE_QUOTE,
    RULE_SIZING,
    RiskLimits,
    RiskVerdict,
    check_entry,
)
from app.strategies.dsl import StrategyDSL

LONG, SHORT = "LONG", "SHORT"
ZERO, HUNDRED = Decimal(0), Decimal(100)
SMALLEST = Decimal("0.00000001")

FUNDING_MS = 4 * HOUR  # how often the venue settles gold perpetuals (fundingInfo, 2026-12-26)
STALE_MS = 5_000  # as the collector: a longer silence is a gap
LATE_MS = 10_000  # an entry decided this long after its bar rests on an old picture
WAIT_MS = 10_000  # how long an entry waits for a proven price
LEVELS = 100  # prices of the book an order may take
STOP_OUT = Decimal("0.5")  # equity below this share of the margin closes the position
MAX_WAITING = 1_000  # changes of the book kept while one bar is checked

TARGET_HIT = "target hit"
STOPPED_OUT = "account too small for the open loss"
END_OF_TEST = "end of test"
CLOSED_BY_OWNER = "closed because the run was stopped"
AFTER_GAP = " (after a gap in the data)"
THIN = " (thin book)"

Features = list[dict[str, Any]]


class Settings(BaseModel):
    """What a run assumes and what it may risk. Money is in the quote currency."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    capital: Decimal = Field(default=Decimal(10_000), ge=100, le=10_000_000, decimal_places=2)
    fee_percent: Decimal = Field(default=Decimal("0.05"), ge=0, le=1, decimal_places=4)
    slippage_ticks: int = Field(default=1, ge=0, le=100)
    latency_ms: int = Field(default=250, ge=0, le=5_000)
    funding_percent: Decimal = Field(default=Decimal("0.01"), ge=0, le=1, decimal_places=4)
    leverage: int = Field(default=1, ge=1, le=10)
    max_qty: Decimal = Field(default=Decimal(10), gt=0, le=100_000, decimal_places=3)
    max_trade_loss: Decimal | None = Field(default=None, gt=0, decimal_places=2)
    max_daily_loss: Decimal | None = Field(default=Decimal(300), gt=0, decimal_places=2)


@dataclass(frozen=True)
class Decision:
    """The strategy at the end of one bar."""

    end_ms: int
    long_entry: bool = False
    long_exit: bool = False
    short_entry: bool = False
    short_exit: bool = False
    time_exit: bool = False
    atr: Decimal | None = None
    features: Features = field(default_factory=list)


@dataclass(frozen=True)
class Quote:
    """The proven book after one change, at the venue's time. Prices in ticks."""

    at_ms: int
    bid: int
    ask: int
    levels: Callable[[], tuple[list[Level], list[Level]]]  # best first; (price, quantity)

    def held(self) -> Quote:
        """A copy that stays as the book moves on."""
        now = self.levels()
        return replace(self, levels=lambda: now)


class Pending(BaseModel):
    kind: Literal["ENTER", "EXIT"]
    side: str  # LONG or SHORT
    reason: str
    signal_ms: int  # the end of the bar that decided
    decided_ms: int | None = None  # when the feed could know it
    atr: Decimal | None = None
    features: Features = Field(default_factory=list)


class Position(BaseModel):
    side: str  # LONG or SHORT
    qty: int  # lot steps
    entry_value: int  # ticks times lot steps, slippage included
    entry_ms: int
    signal_ms: int
    stop: Decimal
    target: Decimal | None
    margin: Decimal
    fee: Decimal
    spread_cost: Decimal
    slippage_cost: Decimal
    max_high: Decimal  # best price it could be closed at so far (a long's bid)
    min_low: Decimal  # and for a short, its ask
    trailed: bool = False
    funding: Decimal = ZERO
    worst: Decimal = ZERO
    best: Decimal = ZERO
    unseen_ms: int = 0  # held without a proven book
    entry_features: Features = Field(default_factory=list)
    features: Features = Field(default_factory=list)  # at the last bar


class State(BaseModel):
    """All that a restart needs. The tick and lot step give the whole numbers their meaning."""

    tick: Decimal
    step: Decimal
    cash: Decimal
    position: Position | None = None
    pending: Pending | None = None
    checked_ms: int = 0  # the last bar decided on: no bar is decided on twice
    quote_ms: int = 0
    trades: int = 0
    events: int = 0
    day: int = -1  # UTC day of `day_net`
    day_net: Decimal = ZERO
    refused: str = ""  # the rule that refused the bar before, so a lasting one is told once
    closing: bool = False  # no more entries; ends when flat


@dataclass(frozen=True)
class Trade:
    seq: int
    side: str
    qty: Decimal
    signal_ms: int
    entry_ms: int
    entry_price: Decimal
    exit_ms: int
    exit_price: Decimal
    exit_reason: str
    stop: Decimal  # where it stood at the end
    target: Decimal | None
    gross: Decimal  # on the fill prices
    fees: Decimal
    funding: Decimal
    net: Decimal
    spread_cost: Decimal  # already inside `gross`, told for information
    slippage_cost: Decimal  # as well
    worst: Decimal
    best: Decimal
    unseen_ms: int
    entry_features: Features
    exit_features: Features


@dataclass(frozen=True)
class Note:
    """A refused entry, or something about the data the owner should know."""

    seq: int
    at_ms: int
    rule: str
    detail: str


def refuse(dsl: StrategyDSL) -> None:
    """What a document may hold for the rule check but not for paper trades."""
    if dsl.risk.partial_exits is not None:
        raise ValidationError("partial exits are not traded on order flow; remove them first")
    methods: set[str] = {dsl.risk.stop_loss.method}
    if dsl.risk.target is not None:
        methods.add(dsl.risk.target.method)
    if dsl.risk.trailing_stop.enabled:
        methods.add(str(dsl.risk.trailing_stop.method))
    if "atr" in methods and atr_indicator_id(dsl) is None:
        raise ValidationError("an ATR stop, target or trail needs an ATR indicator in the strategy")


def _round(value: Decimal, tick: Decimal, way: str) -> Decimal:
    return (value / tick).to_integral_value(way) * tick


class Desk:
    def __init__(
        self, spec: InstrumentSpec, dsl: StrategyDSL, settings: Settings, state: State | None = None
    ) -> None:
        self.spec, self.dsl, self.settings = spec, dsl, settings
        self.state = state or State(tick=spec.tick_size, step=spec.step_size, cash=settings.capital)
        if (self.state.tick, self.state.step) != (spec.tick_size, spec.step_size):
            raise ValidationError("the venue changed the tick or lot size of this contract")
        self.trades: list[Trade] = []  # new ones, until the caller takes them
        self.notes: list[Note] = []
        self.last: Quote | None = None
        self._waiting: int | None = None  # the bar that is being checked
        self._line: list[Quote] = []
        self._halt: tuple[str, str] | None = None
        self._atr_id = atr_indicator_id(dsl)
        unit = spec.tick_size * spec.step_size * spec.contract_multiplier
        self._unit = unit  # money of one tick on one lot step

    # --- what feeds it ---

    @property
    def idle(self) -> bool:
        """Nothing hangs on the next price."""
        state = self.state
        return state.position is None and state.pending is None and self._waiting is None

    @property
    def done(self) -> bool:
        return self.state.closing and self.state.position is None

    def quote(self, quote: Quote) -> None:
        if self._waiting is None:
            self._quote(quote)
        elif len(self._line) < MAX_WAITING:
            self._line.append(quote.held())
        else:
            self._waiting = None
            self._note(quote.at_ms, RULE_DATA_QUALITY, "a bar took too long to check; left out")
            self._drain()

    def bar_over(self, end_ms: int) -> None:
        """A bar ended and is being checked: hold the market until `answer`."""
        if self._waiting is None:
            self._waiting = end_ms
        else:
            why = "a bar was left out: the one before it was still being checked"
            self._note(end_ms, RULE_DATA_QUALITY, why)

    def answer(
        self, end_ms: int, decision: Decision | None, halt: tuple[str, str] | None = None
    ) -> None:
        """`decision` None: the bar could not be checked, so nothing is decided on it. `halt`: a
        rule and its reason that stop new entries, such as the kill switch."""
        if self._waiting != end_ms:
            return  # given up already
        self._waiting, self._halt = None, halt
        if decision is not None:
            self._bar(decision)
        self._drain()

    def _drain(self) -> None:
        line, self._line = self._line, []
        for quote in line:
            self._quote(quote)

    def close(self, reason: str) -> None:
        """Ask for an exit at the next proven price, and no more entries."""
        state = self.state
        state.closing = True
        if state.position is None:
            state.pending = None
        elif state.pending is None or state.pending.kind == "ENTER":
            state.pending = Pending(
                kind="EXIT",
                side=state.position.side,
                reason=reason,
                signal_ms=state.quote_ms,
                decided_ms=state.quote_ms,
            )

    def finish(self) -> None:
        """The recording is over: close at the last price that was seen."""
        if self.state.position is not None and self.last is not None:
            self._exit(self.last, END_OF_TEST)
        self.state.pending = None

    # --- a bar ---

    def _bar(self, d: Decision) -> None:
        state = self.state
        if d.end_ms <= state.checked_ms:
            return
        state.checked_ms = d.end_ms
        if state.position is not None:
            self._hold(state.position, d)
            return
        if state.pending is not None:
            self._refuse(d.end_ms, RULE_QUOTE, "no proven price came in time")
            state.pending = None
        side: str | None = None
        if d.long_entry != d.short_entry and not d.time_exit and not state.closing:
            side = LONG if d.long_entry else SHORT
        if side is None:
            state.refused = ""
            return
        verdict = self._stopped(d.end_ms)
        if verdict is not None:
            self._refuse(d.end_ms, verdict.rule, verdict.reason)
            return
        state.pending = Pending(
            kind="ENTER",
            side=side,
            reason="entry rules met",
            signal_ms=d.end_ms,
            atr=d.atr,
            features=d.features,
        )

    def _hold(self, pos: Position, d: Decision) -> None:
        pos.features = d.features
        values = {} if self._atr_id is None else {self._atr_id: {"value": [d.atr]}}
        ratchet_stop(self.dsl, pos, values, self._atr_id, 0, self.spec.tick_size)
        if self.state.pending is not None:
            return
        rules_met = d.long_exit if pos.side == LONG else d.short_exit
        if d.time_exit or rules_met:
            self.state.pending = Pending(
                kind="EXIT",
                side=pos.side,
                reason=TIME_EXIT if d.time_exit else RULE_EXIT,
                signal_ms=d.end_ms,
            )

    def _stopped(self, at_ms: int) -> RiskVerdict | None:
        """What stops every new entry, whatever its size."""
        if self._halt is not None:
            return RiskVerdict(*self._halt)
        limit = self.settings.max_daily_loss
        lost = self.state.day_net if self.state.day == at_ms // DAY else ZERO
        if (limit is not None and lost <= -limit) or loss_limit_hit(self.dsl, lost):
            return RiskVerdict(
                RULE_MAX_DAILY_LOSS, f"{-lost:.2f} lost today; no entry until 05:30 IST"
            )
        return None

    # --- a price ---

    def _quote(self, q: Quote) -> None:
        state, before = self.state, self.state.quote_ms
        state.quote_ms, self.last = q.at_ms, q
        pos = state.position
        silent = q.at_ms - before if before else 0
        if pos is not None:
            if silent > STALE_MS:
                pos.unseen_ms += silent
            self._fund(pos, q, before)
        if state.pending is not None and self._due(state.pending, q):
            pending, state.pending = state.pending, None
            if pending.kind == "ENTER":
                self._enter(pending, q)
                return  # its stop and target count from the next price on
            self._exit(q, pending.reason)
        pos = state.position
        if pos is not None:
            self._levels(pos, q, AFTER_GAP if silent > STALE_MS else "")

    def _due(self, pending: Pending, q: Quote) -> bool:
        if pending.decided_ms is None:
            pending.decided_ms = q.at_ms
        waited = q.at_ms - pending.decided_ms - self.settings.latency_ms
        if pending.kind == "ENTER":
            late = pending.decided_ms - pending.signal_ms > LATE_MS
            if late or waited > WAIT_MS:
                self.state.pending = None
                why = "the bar was known too late" if late else "no proven price came in time"
                self._refuse(q.at_ms, RULE_DATA_QUALITY if late else RULE_QUOTE, why)
                return False
        return waited >= 0

    def _fund(self, pos: Position, q: Quote, before: int) -> None:
        since = max(before, pos.entry_ms)
        times = q.at_ms // FUNDING_MS - since // FUNDING_MS
        if times > 0:
            value = self._money((q.bid + q.ask) * pos.qty) / 2
            pos.funding += _small(value * self.settings.funding_percent / HUNDRED) * times

    def _levels(self, pos: Position, q: Quote, tag: str) -> None:
        long = pos.side == LONG
        ticks = q.bid if long else q.ask
        price = ticks * self.spec.tick_size
        pnl = self._pnl(pos, ticks * pos.qty)
        pos.worst, pos.best = min(pos.worst, pnl), max(pos.best, pnl)
        if price <= pos.stop if long else price >= pos.stop:
            self._exit(q, stop_reason(pos) + tag)
        elif pos.target is not None and (price >= pos.target if long else price <= pos.target):
            self._exit(q, TARGET_HIT + tag, at=pos.target)
        elif self.state.cash + pnl - pos.funding < STOP_OUT * pos.margin:
            self._exit(q, STOPPED_OUT + tag)
        else:
            pos.max_high, pos.min_low = max(pos.max_high, price), min(pos.min_low, price)

    # --- fills ---

    def _money(self, value: int) -> Decimal:
        return value * self._unit

    def _price(self, value: int, qty: int) -> Decimal:
        return _small(value * self.spec.tick_size / qty)

    def _pnl(self, pos: Position, value: int) -> Decimal:
        return self._money(value - pos.entry_value if pos.side == LONG else pos.entry_value - value)

    def _fee(self, value: int) -> Decimal:
        return _small(self._money(value) * self.settings.fee_percent / HUNDRED)

    def _enter(self, pending: Pending, q: Quote) -> None:
        long, slip, tick = pending.side == LONG, self.settings.slippage_ticks, self.spec.tick_size
        touch = q.ask + slip if long else q.bid - slip
        gap = self._gap(pending, touch * tick)
        if gap is None:
            self._refuse(q.at_ms, RULE_SIZING, "the ATR is not known yet, so there is no stop")
            return
        qty = self._size(touch, gap)
        if qty < 1:
            self._refuse(q.at_ms, RULE_SIZING, "the size comes to less than one lot step")
            return
        value, left, _ = _take(q.levels()[1 if long else 0], qty)
        if left:
            self._refuse(q.at_ms, RULE_QUOTE, "the visible book does not hold this size")
            return
        spread = 2 * value - (q.bid + q.ask) * qty  # twice what the way from the middle costs
        value += slip * qty if long else -slip * qty
        margin = self._money(value) / self.settings.leverage
        verdict = check_entry(
            RiskLimits(
                kill_switch=False,  # the halt of the bar's check has answered for it
                max_order_qty=int(self.settings.max_qty / self.spec.step_size),
                max_notional=None,
                max_open_positions=1,
                other_open_positions=0,
                margin_required=margin,
                free_cash=self.state.cash,
                max_trade_loss=self.settings.max_trade_loss,
            ),
            qty,
            self._money(value),
            _small(self._money(qty) * gap / tick),
        )
        if verdict is not None:
            reason = verdict.reason
            if verdict.rule == RULE_MAX_ORDER_QTY:
                reason = f"{self.spec.qty_text(qty)} is over the limit of {self.settings.max_qty}"
            self._refuse(q.at_ms, verdict.rule, reason)
            return
        price = value * tick / qty
        stop = _round(price - gap if long else price + gap, tick, _way(long))
        fee = self._fee(value)
        self.state.cash -= fee
        self.state.refused = ""
        now = (q.bid if long else q.ask) * tick
        self.state.position = Position(
            side=pending.side,
            qty=qty,
            entry_value=value,
            entry_ms=q.at_ms,
            signal_ms=pending.signal_ms,
            stop=stop,
            target=self._target(pending, price, abs(price - stop)),
            margin=_small(margin),
            fee=fee,
            spread_cost=abs(self._money(spread)) / 2,
            slippage_cost=self._money(slip * qty),
            max_high=now,
            min_low=now,
            entry_features=pending.features,
            features=pending.features,
        )

    def _gap(self, pending: Pending, price: Decimal) -> Decimal | None:
        stop = self.dsl.risk.stop_loss
        return _distance(stop.method, stop.value, price, pending.atr)

    def _target(self, pending: Pending, price: Decimal, risk: Decimal) -> Decimal | None:
        target = self.dsl.risk.target
        if target is None:
            return None
        if target.method == "rr":
            reach: Decimal | None = target.value * risk
        else:
            reach = _distance(target.method, target.value, price, pending.atr)
        if reach is None:
            return None
        long = pending.side == LONG
        found = _round(price + reach if long else price - reach, self.spec.tick_size, _way(long))
        return found if found > 0 else None

    def _size(self, touch: int, gap: Decimal) -> int:
        """Lot steps by the strategy's own sizing, never more than the margin and its fee allow."""
        risk, equity = self.dsl.risk, self.state.cash
        step_value = self._money(touch)
        step_loss = self._money(1) * gap / self.spec.tick_size
        sizing = risk.position_sizing
        if sizing.method == "fixed_qty":
            steps = sizing.value / self.spec.step_size
        elif sizing.method == "percent_capital":
            steps = equity * sizing.value / HUNDRED / step_value
        else:
            steps = equity * sizing.value / HUNDRED / step_loss
        if risk.max_risk_per_trade is not None:
            steps = min(steps, risk.max_risk_per_trade / step_loss)
        held = Decimal(1) / self.settings.leverage + self.settings.fee_percent / HUNDRED
        room = Decimal("0.999")  # deeper prices of the book cost a little more than the best one
        steps = min(steps, equity * room / (step_value * held))
        return max(0, int(steps))

    def _exit(self, q: Quote, reason: str, at: Decimal | None = None) -> None:
        """At the price of a resting order (`at`), or into the book."""
        state, pos, tick = self.state, self.state.position, self.spec.tick_size
        assert pos is not None
        long, qty = pos.side == LONG, pos.qty
        spread_cost = slippage_cost = ZERO
        if at is not None:
            value = int(at / tick) * qty
        else:
            value, left, last = _take(q.levels()[0 if long else 1], qty)
            if left:  # the rest at the worst price that could be seen
                value += left * (last or (q.bid if long else q.ask))
                reason += THIN
            spread_cost = abs(self._money((q.bid + q.ask) * qty - 2 * value)) / 2
            slip = self.settings.slippage_ticks * qty
            slippage_cost = self._money(slip)
            value += -slip if long else slip
        fee, gross = self._fee(value), self._pnl(pos, value)
        net = gross - pos.fee - fee - pos.funding
        state.cash += gross - fee - pos.funding  # the entry's fee went at the entry
        state.trades += 1
        day = q.at_ms // DAY
        state.day_net = net + (state.day_net if state.day == day else ZERO)
        state.day = day
        state.position = state.pending = None
        self.trades.append(
            Trade(
                seq=state.trades,
                side=pos.side,
                qty=qty * self.spec.step_size,
                signal_ms=pos.signal_ms,
                entry_ms=pos.entry_ms,
                entry_price=self._price(pos.entry_value, qty),
                exit_ms=q.at_ms,
                exit_price=self._price(value, qty),
                exit_reason=reason,
                stop=pos.stop,
                target=pos.target,
                gross=gross,
                fees=pos.fee + fee,
                funding=pos.funding,
                net=net,
                spread_cost=pos.spread_cost + spread_cost,
                slippage_cost=pos.slippage_cost + slippage_cost,
                worst=min(pos.worst, gross),
                best=max(pos.best, gross),
                unseen_ms=pos.unseen_ms,
                entry_features=pos.entry_features,
                exit_features=pos.features,
            )
        )

    # --- records ---

    def _refuse(self, at_ms: int, rule: str, detail: str) -> None:
        """A rule that refuses bar after bar is told at the first one."""
        if self.state.refused != rule:
            self._note(at_ms, rule, f"entry refused: {detail}")
        self.state.refused = rule

    def _note(self, at_ms: int, rule: str, detail: str) -> None:
        self.state.events += 1
        self.notes.append(Note(self.state.events, at_ms, rule, detail))

    def take(self) -> tuple[list[Trade], list[Note]]:
        """The records since the last call."""
        found = self.trades, self.notes
        self.trades, self.notes = [], []
        return found

    def open_pnl(self) -> Decimal | None:
        """Before fees, at the price the position could be closed at now."""
        pos = self.state.position
        if pos is None or self.last is None:
            return None
        return self._pnl(pos, (self.last.bid if pos.side == LONG else self.last.ask) * pos.qty)


def _small(value: Decimal) -> Decimal:
    return value.quantize(SMALLEST, ROUND_HALF_UP)


def _way(long: bool) -> str:
    return ROUND_CEILING if long else ROUND_FLOOR


def _distance(method: str, value: Decimal, price: Decimal, atr: Decimal | None) -> Decimal | None:
    if method == "percent":
        return price * value / HUNDRED
    if method == "points":
        return value
    return None if atr is None else atr * value


def _take(levels: list[Level], qty: int) -> tuple[int, int, int | None]:
    """Price times quantity of taking `qty` from the best price on, what is left over, and the last
    price reached."""
    value, last = 0, None
    for price, resting in levels:
        part = min(qty, resting)
        value, qty, last = value + price * part, qty - part, price
        if not qty:
            break
    return value, qty, last
