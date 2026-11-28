"""Multi-leg option replay for the Indian backtest (D111, docs/28). Pure: no database access.

One position is 2 to 4 option legs entered together at one bar's open and exited together. The
position is watched through one number, the NET premium per unit of the structure:

    net = sum over legs of (+1 for BUY, -1 for SELL) x ratio x leg premium

A positive net at entry is a net DEBIT (paid); a negative one is a net CREDIT (received). The
watched price is the debit's current value, or the credit's current cost to close. A debit
behaves like a long position in that price (stop below, target above); a credit like a short
one (stop above, target below). So one trade row per position has an entry price, an exit price
and a profit that is exactly the sum of its legs.

No look-ahead: contracts are chosen from the decision bar's close and date, the entry fills at
the next bar's open, and stop and target are tested only on bars after the fill bar, the stop
first.

Inside a bar the legs are only priced together at moments where every leg has a price for the
same instant:
- MODEL premiums: at underlying prices of the bar (open, high, low, close and any leg strike
  between low and high). When a level is reached at one of them, the underlying price where the
  net premium first reaches the level is found by bisection from the open, and every leg fills
  at its model premium there.
- REAL premiums: at the bar's open and close only. The highs and lows of different contracts'
  candles did not happen at the same moment, so they are never added together.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.backtest.costs import CostBreakdown
from app.backtest.exit_fill import GAP_THROUGH_TAG
from app.backtest.simulator import (
    HUNDRED,
    RULE_EXIT,
    STOP_HIT,
    TIME_EXIT,
    ZERO,
    LegFill,
    SimConfig,
    SimResult,
    SimulationError,
    Skip,
    TradeRecord,
    _floor,
    _sell_costs,
    _tick_down,
    _tick_up,
    buy_fill,
    loss_limit_hit,
    lot_for,
    raw_ohlc,
    sell_fill,
    time_exit_due,
)
from app.core.time import to_ist
from app.fno.expiry import entry_blocked
from app.fno.lots import qty_from_lots
from app.live.errors import LiveDataGap
from app.live.premium import LiveOptionPricer
from app.options.pricer import OptionPricer, settlement
from app.options.selection import OptionContract
from app.strategies.dsl import OptionLeg, StrategyDSL
from app.strategies.engine import Bar, entry_allowed, exit_met, prepare

NET_DEBIT = "NET_DEBIT"
NET_CREDIT = "NET_CREDIT"
TARGET_HIT = "target hit"
EXPIRY = "EXPIRY"
MAX_BISECTIONS = 40
MARGIN_RULE = "PER_LEG_NO_HEDGE_BENEFIT"
MARGIN_NOTE = (
    "Conservative: every short leg blocks the full short-option margin of the margin model and "
    "every long leg blocks its premium. No hedge benefit is given for the long legs, so a real "
    "broker would block less for a spread or an iron condor."
)

Prices = tuple[Decimal, ...]


@dataclass
class _Leg:
    spec: OptionLeg
    contract: OptionContract
    qty: int
    entry_price: Decimal
    entry_costs: CostBreakdown
    margin: Decimal


@dataclass
class _Position:
    number: int
    legs: list[_Leg]
    units: int  # lots x lot size; a leg's quantity is units x its ratio
    entry_ts: datetime
    entry_index: int
    entry_price: Decimal  # the debit paid or the credit received, per unit (always positive)
    debit: bool
    stop: Decimal
    target: Decimal | None
    expiry: date
    low: Decimal
    high: Decimal


@dataclass
class _Account:
    cash: Decimal
    pos: _Position | None = None
    trades: list[TradeRecord] = field(default_factory=list)
    turnover: Decimal = ZERO
    realized: dict[date, Decimal] = field(default_factory=dict)
    positions: int = 0


def _sign(leg: OptionLeg) -> int:
    return 1 if leg.action == "BUY" else -1


def net_premium(legs: Sequence[OptionLeg], prices: Sequence[Decimal]) -> Decimal:
    """Per unit of the structure: positive is a debit, negative a credit."""
    return sum(
        (_sign(leg) * leg.ratio * price for leg, price in zip(legs, prices, strict=True)), ZERO
    )


def _sum_costs(items: Sequence[CostBreakdown]) -> CostBreakdown:
    return CostBreakdown(
        brokerage=sum((c.brokerage for c in items), ZERO),
        stt=sum((c.stt for c in items), ZERO),
        exchange_txn=sum((c.exchange_txn for c in items), ZERO),
        sebi_fee=sum((c.sebi_fee for c in items), ZERO),
        stamp_duty=sum((c.stamp_duty for c in items), ZERO),
        gst=sum((c.gst for c in items), ZERO),
    )


def _leg_margin(
    config: SimConfig, leg: OptionLeg, price: Decimal, qty: int, spot: Decimal
) -> Decimal:
    """Long leg: the premium. Short leg: the margin model's short-option requirement. Each leg is
    charged on its own (no hedge benefit)."""
    if config.margin_model is None:
        raise SimulationError("a multi-leg run needs the F&O margin model")
    side = "LONG" if leg.action == "BUY" else "SHORT"
    return config.margin_model.option_required(price * qty, spot * qty, side, config.underlying)


class _Replay:
    def __init__(
        self,
        dsl: StrategyDSL,
        config: SimConfig,
        pricers: Sequence[OptionPricer],
        result: SimResult,
    ) -> None:
        if dsl.options is None or len(dsl.options) != len(pricers):
            raise SimulationError("a multi-leg run needs one pricer for every leg")
        if dsl.option is not None or dsl.risk.partial_exits is not None:
            raise SimulationError(
                "multi-leg options cannot be combined with the single option selector or with "
                "partial exits"
            )
        real = [isinstance(p, LiveOptionPricer) for p in pricers]
        if any(real) and not all(real):
            raise SimulationError("premium sources are never mixed inside a run")
        self.dsl = dsl
        self.legs = list(dsl.options)
        self.config = config
        self.pricers = list(pricers)
        self.real = all(real)
        self.result = result
        self.book = _Account(cash=config.initial_capital)

    # -- prices ----------------------------------------------------------------------------

    def price(self, prices: Sequence[Decimal], debit: bool) -> Decimal:
        net = net_premium(self.legs, prices)
        return net if debit else -net

    def at_spot(self, spot: Decimal, ts: datetime, contracts: Sequence[OptionContract]) -> Prices:
        """Model premiums of every leg at one underlying price. Never used with real premiums."""
        return tuple(p.premium(spot, ts, c) for p, c in zip(self.pricers, contracts, strict=True))

    def bar_prices(
        self,
        ohlc: tuple[Decimal, Decimal, Decimal, Decimal],
        ts: datetime,
        contracts: Sequence[OptionContract],
    ) -> tuple[Prices, Prices]:
        """Every leg's premium at the bar open and at the bar close."""
        bars = [
            p.ohlc(ohlc[0], ohlc[1], ohlc[2], ohlc[3], ts, c)
            for p, c in zip(self.pricers, contracts, strict=True)
        ]
        return tuple(b[0] for b in bars), tuple(b[3] for b in bars)

    # -- entry -----------------------------------------------------------------------------

    def open(
        self,
        bar: Bar,
        index: int,
        day: date,
        contracts: Sequence[OptionContract],
        opens: Prices,
        spot: Decimal,
    ) -> None:
        cfg, risk = self.config, self.dsl.risk
        fills = tuple(
            buy_fill(p, cfg) if leg.action == "BUY" else sell_fill(p, cfg)
            for leg, p in zip(self.legs, opens, strict=True)
        )
        if any(f <= 0 for f in fills):
            self.skip(bar, "a leg has no premium at the fill bar; entry not taken")
            return
        net = net_premium(self.legs, fills)
        if net == 0:
            self.skip(bar, "the net premium is zero, so a stop and a target cannot be set")
            return
        debit = net > 0
        entry = abs(net)
        tick = cfg.tick_size
        distance = self.distance(risk.stop_loss.method, risk.stop_loss.value, entry)
        stop = _tick_up(entry - distance, tick) if debit else _tick_down(entry + distance, tick)
        per_unit = entry - stop if debit else stop - entry
        if per_unit <= 0:
            self.skip(bar, "invalid stop distance")
            return
        target: Decimal | None = None
        if risk.target is not None:
            reach = self.distance(risk.target.method, risk.target.value, entry)
            target = _tick_up(entry + reach, tick) if debit else _tick_down(entry - reach, tick)

        lot = lot_for(cfg, day, "")
        if lot <= 0:
            self.skip(bar, "LOT_SIZE: lot size is not known")
            return

        def blocked(units: int) -> list[Decimal]:
            return [
                _leg_margin(cfg, leg, f, units * leg.ratio, spot)
                for leg, f in zip(self.legs, fills, strict=True)
            ]

        sizing = risk.position_sizing
        cash = self.book.cash
        if cfg.lots_override is not None:
            try:
                lots = qty_from_lots(cfg.lots_override, lot) // lot
            except ValueError as exc:
                self.skip(bar, f"LOT_SIZE: {exc}")
                return
        elif sizing.method == "fixed_qty":
            qty = _floor(sizing.value)
            if qty <= 0 or qty % lot != 0:
                self.skip(bar, "LOT_SIZE: quantity is not a multiple of the lot size")
                return
            lots = qty // lot
        elif sizing.method == "percent_capital":
            per_lot = sum(blocked(lot), ZERO)
            if per_lot <= 0:
                self.skip(bar, "MARGIN: the capital blocked per lot is zero")
                return
            lots = _floor(cash * sizing.value / HUNDRED / per_lot)
        else:  # risk_per_trade: percent of cash lost if the stop is hit
            lots = _floor(cash * sizing.value / HUNDRED / (per_unit * lot))
        if risk.max_risk_per_trade is not None and cfg.lots_override is None:
            lots = min(lots, _floor(risk.max_risk_per_trade / (per_unit * lot)))
        if lots <= 0:
            self.skip(bar, "size below one lot or insufficient cash")
            return
        units = lots * lot
        margins = blocked(units)
        costs = [
            cfg.cost_model.leg(leg.action, f * units * leg.ratio)
            for leg, f in zip(self.legs, fills, strict=True)
        ]
        needed = sum(margins, ZERO) + sum((c.total for c in costs), ZERO)
        if cash < needed:
            self.skip(bar, "MARGIN: free cash is below required margin")
            return
        self.book.cash -= needed
        self.book.turnover += sum(
            (f * units * leg.ratio for leg, f in zip(self.legs, fills, strict=True)), ZERO
        )
        self.book.positions += 1
        self.book.pos = _Position(
            number=self.book.positions,
            legs=[
                _Leg(leg, contract, units * leg.ratio, f, cost, margin)
                for leg, contract, f, cost, margin in zip(
                    self.legs, contracts, fills, costs, margins, strict=True
                )
            ],
            units=units,
            entry_ts=bar.ts,
            entry_index=index,
            entry_price=entry,
            debit=debit,
            stop=stop,
            target=target,
            expiry=contracts[0].expiry,
            low=entry,
            high=entry,
        )

    @staticmethod
    def distance(method: str, value: Decimal, entry: Decimal) -> Decimal:
        if method == "percent":
            return entry * value / HUNDRED
        if method == "points":
            return value
        raise SimulationError("a multi-leg stop or target is percent or points of the net premium")

    def skip(self, bar: Bar, reason: str) -> None:
        self.result.skipped.append(Skip(bar.ts, reason))

    # -- exit ------------------------------------------------------------------------------

    def close(self, bar: Bar, prices: Sequence[Decimal], reason: str, *, settle: bool) -> None:
        """Close every leg at `prices` (already final: slippage, if any, is applied by the
        caller). `settle` marks an expiry settlement at intrinsic value."""
        book, cm = self.book, self.config.cost_model
        pos = book.pos
        if pos is None:
            return
        fills: list[LegFill] = []
        buy_side: list[CostBreakdown] = []
        sell_side: list[CostBreakdown] = []
        for leg, price in zip(pos.legs, prices, strict=True):
            value = leg.qty * price
            if leg.spec.action == "BUY":
                exit_costs = _sell_costs(cm, value, value if settle else None)
                buy_side.append(leg.entry_costs)
                sell_side.append(exit_costs)
            else:
                exit_costs = cm.leg("BUY", value)
                sell_side.append(leg.entry_costs)
                buy_side.append(exit_costs)
            fill = LegFill(
                action=leg.spec.action,
                contract=leg.contract,
                ratio=leg.spec.ratio,
                qty=leg.qty,
                entry_price=leg.entry_price,
                exit_price=price,
                entry_costs=leg.entry_costs,
                exit_costs=exit_costs,
                margin=leg.margin,
            )
            book.cash += leg.margin + fill.gross_pnl - exit_costs.total
            book.turnover += value
            fills.append(fill)
        exit_price = self.price(prices, pos.debit)
        pos.low, pos.high = min(pos.low, exit_price), max(pos.high, exit_price)
        units = Decimal(pos.units)
        if pos.debit:
            mae, mfe = (pos.low - pos.entry_price) * units, (pos.high - pos.entry_price) * units
        else:
            mae, mfe = (pos.entry_price - pos.high) * units, (pos.entry_price - pos.low) * units
        trade = TradeRecord(
            qty=pos.units,
            entry_ts=pos.entry_ts,
            entry_price=pos.entry_price,
            exit_ts=bar.ts,
            exit_price=exit_price,
            exit_reason=reason,
            entry_value=pos.units * pos.entry_price,
            exit_value=pos.units * exit_price,
            buy_costs=_sum_costs(buy_side),
            sell_costs=_sum_costs(sell_side),
            mae=mae,
            mfe=mfe,
            side="LONG" if pos.debit else "SHORT",
            margin=sum((leg.margin for leg in pos.legs), ZERO),
            position=pos.number,
            legs=tuple(fills),
        )
        day = to_ist(bar.ts).date()
        book.realized[day] = book.realized.get(day, ZERO) + trade.net_pnl
        book.trades.append(trade)
        book.pos = None

    def market_prices(self, pos: _Position, prices: Sequence[Decimal]) -> Prices:
        """Market exit: long legs are sold and short legs bought back, each with slippage."""
        cfg = self.config
        return tuple(
            sell_fill(p, cfg) if leg.spec.action == "BUY" else buy_fill(p, cfg)
            for leg, p in zip(pos.legs, prices, strict=True)
        )

    def reached(self, pos: _Position, price: Decimal) -> str | None:
        """STOP, TARGET or None for one observed price. The stop is asked first."""
        if (price <= pos.stop) if pos.debit else (price >= pos.stop):
            return "STOP"
        if pos.target is not None and (
            (price >= pos.target) if pos.debit else (price <= pos.target)
        ):
            return "TARGET"
        return None

    def test_levels(
        self,
        bar: Bar,
        ohlc: tuple[Decimal, Decimal, Decimal, Decimal],
        opens: Prices,
        closes: Prices,
    ) -> None:
        pos = self.book.pos
        if pos is None:
            return
        contracts = [leg.contract for leg in pos.legs]
        at_open = self.price(opens, pos.debit)
        pos.low, pos.high = min(pos.low, at_open), max(pos.high, at_open)
        hit = self.reached(pos, at_open)
        if hit == "STOP":
            gap = at_open != pos.stop
            self.close(bar, opens, STOP_HIT + (GAP_THROUGH_TAG if gap else ""), settle=False)
            return
        if hit == "TARGET":
            self.close(bar, opens, TARGET_HIT, settle=False)
            return
        if self.real:
            observed: list[tuple[Decimal | None, Prices]] = [(None, closes)]
        else:
            und_open, und_high, und_low, und_close = ohlc
            spots = {und_high, und_low, und_close}
            spots.update(c.strike for c in contracts if und_low < c.strike < und_high)
            ordered = sorted(spots, key=lambda s: (abs(s - und_open), s))
            observed = [(s, self.at_spot(s, bar.ts, contracts)) for s in ordered]
        seen = [(spot, prices, self.price(prices, pos.debit)) for spot, prices in observed]
        for _, _, value in seen:
            pos.low, pos.high = min(pos.low, value), max(pos.high, value)
        for wanted, reason in (("STOP", STOP_HIT), ("TARGET", TARGET_HIT)):
            for spot, prices, value in seen:
                if self.reached(pos, value) != wanted:
                    continue
                if spot is not None:
                    prices = self.crossing(pos, bar.ts, contracts, ohlc[0], spot, wanted)
                self.close(bar, prices, reason, settle=False)
                return

    @staticmethod
    def _target_reached(pos: _Position, price: Decimal) -> bool:
        return pos.target is not None and (
            (price >= pos.target) if pos.debit else (price <= pos.target)
        )

    def crossing(
        self,
        pos: _Position,
        ts: datetime,
        contracts: Sequence[OptionContract],
        start: Decimal,
        end: Decimal,
        wanted: str,
    ) -> Prices:
        """Leg premiums at the underlying price, between the open (level not reached) and `end`
        (reached), where the net premium first reaches the level. Bisection to one tick of the
        underlying; the result is always on the reached side."""

        def is_reached(value: Decimal) -> bool:
            if wanted == "STOP":
                return (value <= pos.stop) if pos.debit else (value >= pos.stop)
            return self._target_reached(pos, value)

        lo, hi = start, end
        prices = self.at_spot(hi, ts, contracts)
        for _ in range(MAX_BISECTIONS):
            if abs(hi - lo) <= self.config.tick_size:
                break
            mid = (lo + hi) / 2
            at_mid = self.at_spot(mid, ts, contracts)
            if is_reached(self.price(at_mid, pos.debit)):
                hi, prices = mid, at_mid
            else:
                lo = mid
        return prices


def simulate_multileg(
    dsl: StrategyDSL,
    bars: Sequence[Bar],
    config: SimConfig,
    pricers: Sequence[OptionPricer],
    start_ts: datetime | None = None,
) -> SimResult:
    """Replay a multi-leg option strategy. `pricers[i]` selects and prices `dsl.options[i]`; all
    of them use the model or all of them use real candles. Deterministic."""
    if not bars:
        raise SimulationError("no bars to simulate")
    result = SimResult()
    replay = _Replay(dsl, config, pricers, result)
    book = replay.book
    values = prepare(dsl, bars)
    n = len(bars)
    first = next((i for i, b in enumerate(bars) if start_ts is None or b.ts >= start_ts), n)
    if first == n:
        raise SimulationError("no bars in the requested range")
    days = [to_ist(b.ts).date() for b in bars]
    pending: str | None = None  # "ENTER" or "EXIT", decided on the previous bar
    pending_reason = RULE_EXIT
    pending_contracts: tuple[OptionContract, ...] = ()
    blocked_days: set[date] = set()

    for i, bar in enumerate(bars):
        day = days[i]
        last_of_day = i + 1 == n or days[i + 1] != day
        ohlc = raw_ohlc(bar, config)
        und_open, und_close = ohlc[0], ohlc[3]
        contracts: tuple[OptionContract, ...] = ()
        if book.pos is not None:
            contracts = tuple(leg.contract for leg in book.pos.legs)
        elif pending == "ENTER":
            contracts = pending_contracts
        opens: Prices = ()
        closes: Prices = ()
        if contracts:
            try:
                opens, closes = replay.bar_prices(ohlc, bar.ts, contracts)
            except LiveDataGap as gap:
                # Real premiums only: a held position with a missing premium stops the run; an
                # entry with one is not taken. The model never fills the hole (D108).
                if book.pos is not None:
                    raise
                replay.skip(bar, f"REAL_PREMIUM: {gap}; entry not taken (no leg is entered)")
                pending, contracts = None, ()

        # 1. Orders decided on bar i-1 fill at the open of bar i, every leg together.
        if pending == "EXIT" and book.pos is not None:
            replay.close(bar, replay.market_prices(book.pos, opens), pending_reason, settle=False)
        elif pending == "ENTER" and book.pos is None and contracts:
            if entry_blocked(day, contracts[0].expiry, config.no_entry_days_before_expiry):
                replay.skip(bar, "EXPIRY: no new entries this close to expiry")
            else:
                replay.open(bar, i, day, contracts, opens, und_open)
        pending = None
        held = book.pos is not None

        # 2. Stop and target on the net premium, on bars after the fill bar; the stop first.
        if book.pos is not None and book.pos.entry_index < i:
            replay.test_levels(bar, ohlc, opens, closes)

        # 3. Expiry: every leg settles at intrinsic value from the underlying close.
        pos = book.pos
        if pos is not None and day == pos.expiry and last_of_day:
            settled = tuple(
                settlement(leg.contract.right, leg.contract.strike, und_close) for leg in pos.legs
            )
            replay.close(bar, settled, EXPIRY, settle=True)

        # 4. Mark to market at the bar close (inside the requested range only).
        if i >= first:
            if held or book.pos is not None:
                result.bars_in_position += 1
            equity = book.cash
            if book.pos is not None:
                for leg, mark in zip(book.pos.legs, closes, strict=True):
                    change = (mark - leg.entry_price) * leg.qty
                    equity += leg.margin + (change if leg.spec.action == "BUY" else -change)
            result.equity.append((bar.ts, equity))

        # 5. Decide for bar i+1 using bar i only.
        if not last_of_day and i + 1 < n and i + 1 >= first:
            timed_out = time_exit_due(dsl, bars[i + 1].ts)
            if book.pos is None:
                if timed_out or not entry_allowed(dsl, bars, values, i):
                    continue
                if loss_limit_hit(dsl, book.realized.get(day, ZERO)):
                    if day not in blocked_days:
                        blocked_days.add(day)
                        replay.skip(bar, "max daily loss reached; no new entries today")
                    continue
                chosen = tuple(p.select(und_close, day) for p in replay.pricers)
                if entry_blocked(days[i + 1], chosen[0].expiry, config.no_entry_days_before_expiry):
                    replay.skip(bar, "EXPIRY: no new entries this close to expiry")
                else:
                    pending, pending_contracts = "ENTER", chosen
            elif exit_met(dsl, values, i):
                pending, pending_reason = "EXIT", RULE_EXIT
            elif timed_out:
                pending, pending_reason = "EXIT", TIME_EXIT

    result.trades = book.trades
    result.turnover = book.turnover
    return result
