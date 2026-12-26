"""Orders on a demo account, carried out by the bridge (docs/29 section 12, D115).

Safety rules (docs/29 section 2) in code:
  1. Demo only: an order is queued only when the connection's account trade mode is demo, the
     server switch MT5_ORDERS_ENABLED is on, and every check below passes. The bridge checks the
     account mode again.
  2. The app decides: every order passes `place` first; a refused order is stored as `rejected`
     with the checks that ran and is never sent. The bridge has limits of its own.
  3. Nothing fires late: a queued order expires 5 seconds after it is made; if the bridge was not
     checking in, it is cancelled. Nothing is ever replayed.
  4. Exactly once: the order id is made here and written into the MT5 comment as `AB:<12 chars>`.
     An order is handed to the bridge at most once; when no result comes it becomes `unknown`
     and is settled from what later check-ins show, never sent again.
  7. Stop loss and take profit travel with the order.

Money, prices and volumes are Decimal here and strings in JSON. Text from the terminal is data.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.time import as_utc, now_utc
from app.db.models import (
    MT5_ORDER_ACTIONS,
    MT5_ORDER_FINAL,
    Mt5Connection,
    Mt5Deal,
    Mt5Deployment,
    Mt5Order,
    Mt5Symbol,
)
from app.mt5 import account_data, clean, risk

ORDER_TTL = timedelta(seconds=5)  # an order is dropped if it is older than this when it arrives
UNKNOWN_AFTER = timedelta(seconds=10)  # sent, and no result: status unknown
GIVE_UP_AFTER = timedelta(seconds=60)  # unknown and no trace at the broker: it was not carried out
# Broker return codes that do not say whether the request was acted on: request processing error,
# timeout, no connection with the trade server. A "rejected" carrying one is not a refusal (D153).
UNCLEAR_RETCODES = frozenset({10011, 10012, 10031})
BRIDGE_FRESH = timedelta(seconds=3)  # the last check-in must be at least this recent
QUOTE_FRESH = timedelta(seconds=3)
QUOTE_TICK_MAX = timedelta(seconds=10)  # an opening order needs a tick no older than this
MIN_LEFT = timedelta(milliseconds=1500)  # an order with less time left is expired, not handed out
HAND_OUT_MAX = 5
RAW_KEPT = 150  # how much of an unreadable result is kept
MAX_DEVIATION = 1000
DEFAULT_DEVIATION = 20
OPENING = ("market", "limit", "stop")
IN_FLIGHT = ("queued", "sent", "unknown")
TAG_LENGTH = 12
TAG = re.compile(rf"AB:[0-9a-f]{{{TAG_LENGTH}}}")  # our tag inside a terminal comment
PENDING = ("limit", "stop")  # the actions that leave an order waiting at the broker
SOURCE = "manual"
BOT_SOURCE = "bot:"  # a bot's orders carry "bot:" and the deployment id as their source
OUTCOMES = {"done": "done", "rejected": "rejected", "expired": "expired"}
# MT5 SYMBOL_TRADE_MODE: 0 disabled, 1 long only, 2 short only, 3 close only, 4 full
TRADE_BUY = (1, 4)
TRADE_SELL = (2, 4)
ZERO = Decimal(0)


class OrderNotSent(AppError):
    """A result arrived for an order that was never handed to the bridge."""

    code = "MT5_ORDER_NOT_SENT"
    http_status = 409


class Refused(Exception):
    """A check failed. The name and detail are stored with the order."""

    def __init__(self, name: str, detail: str) -> None:
        super().__init__(detail)
        self.name = name
        self.detail = detail


@dataclass(frozen=True)
class OrderRequest:
    action: str
    symbol: str | None = None
    side: str | None = None
    volume: Decimal | None = None
    price: Decimal | None = None
    sl: Decimal | None = None  # None: not given (a modify keeps the current stop); 0 removes it
    tp: Decimal | None = None
    deviation_points: int = DEFAULT_DEVIATION
    position_ticket: int | None = None
    order_ticket: int | None = None


# ------------------------------------------------------------------ the request


def _decimal(value: Any, name: str) -> Decimal | None:
    if value is None:
        return None
    return Decimal(clean.amount(value, name))


def parse_request(raw: dict[str, Any]) -> OrderRequest:
    """A malformed request is a 422 and is not stored. A well-formed one that breaks a rule is
    stored as rejected by `place`."""
    action = raw.get("action")
    if action not in MT5_ORDER_ACTIONS:
        raise ValidationError(f"action must be one of {', '.join(MT5_ORDER_ACTIONS)}")
    side = raw.get("side")
    if side is not None and side not in clean.SIDES:
        raise ValidationError("side must be buy or sell")
    symbol = raw.get("symbol")
    if symbol is not None:
        symbol = clean.symbol_name(symbol, "symbol")
    deviation = raw.get("deviation_points", DEFAULT_DEVIATION)
    deviation = clean.whole(deviation, "deviation_points", 0, MAX_DEVIATION)
    request = OrderRequest(
        action=action,
        symbol=symbol,
        side=side,
        volume=_decimal(raw.get("volume"), "volume"),
        price=_decimal(raw.get("price"), "price"),
        sl=_decimal(raw.get("sl"), "sl"),
        tp=_decimal(raw.get("tp"), "tp"),
        deviation_points=deviation,
        position_ticket=None
        if raw.get("position_ticket") is None
        else clean.whole(raw["position_ticket"], "position_ticket", 1),
        order_ticket=None
        if raw.get("order_ticket") is None
        else clean.whole(raw["order_ticket"], "order_ticket", 1),
    )
    for name in ("volume", "price"):
        value = getattr(request, name)
        if value is not None and value <= ZERO:
            raise ValidationError(f"{name} must be more than 0")
    for name in ("sl", "tp"):
        value = getattr(request, name)
        if value is not None and value < ZERO:
            raise ValidationError(f"{name} must not be negative")
    _required(request)
    return request


def _required(r: OrderRequest) -> None:
    def need(*names: str) -> None:
        for name in names:
            if getattr(r, name) is None:
                raise ValidationError(f"{name} is required for {r.action}")

    def refuse(*names: str) -> None:
        for name in names:
            if getattr(r, name) is not None:
                raise ValidationError(f"{name} does not apply to {r.action}")

    if r.action == "market":
        need("symbol", "side", "volume")
        refuse("price", "position_ticket", "order_ticket")
    elif r.action in ("limit", "stop"):
        need("symbol", "side", "volume", "price")
        refuse("position_ticket", "order_ticket")
    elif r.action == "modify_position":
        need("position_ticket")
        refuse("price", "volume", "side", "order_ticket")
        if r.sl is None and r.tp is None:
            raise ValidationError("give a stop loss, a take profit or both")
    elif r.action == "modify_order":
        need("order_ticket")
        refuse("volume", "side", "position_ticket")
        if r.price is None and r.sl is None and r.tp is None:
            raise ValidationError("give a price, a stop loss, a take profit or any of them")
    elif r.action == "cancel_order":
        need("order_ticket")
        refuse("price", "volume", "side", "sl", "tp", "position_ticket")
    else:  # close_position
        need("position_ticket")
        refuse("price", "side", "sl", "tp", "order_ticket")


# ------------------------------------------------------------------ small helpers


def tag_for(order_id: str) -> str:
    return f"AB:{order_id[:TAG_LENGTH]}"


def _fmt(value: Decimal) -> str:
    return clean.show(value)


def _price_text(value: Decimal | None, digits: int) -> str | None:
    if value is None:
        return None
    return format(value.quantize(Decimal(1).scaleb(-digits)), "f")


def quote_age(time_msc: Any, now: datetime) -> timedelta | None:
    """How old a tick is by its own time. The bridge turns the terminal's server-time stamp into
    UTC with the server's offset before it reports it, so `time_msc` is UTC milliseconds."""
    if not isinstance(time_msc, int):
        return None
    return timedelta(milliseconds=int(now.timestamp() * 1000) - time_msc)


def _minutes(clock: str) -> int:
    hour, minute = clock.split(":")
    return int(hour) * 60 + int(minute)


def in_session(sessions: dict[str, Any], moment: datetime) -> bool:
    """Whether `moment` (UTC) falls inside one of the symbol's trading ranges (UTC, `24:00` ok)."""
    day = clean.DAYS[moment.weekday()]
    now_minute = moment.hour * 60 + moment.minute
    return any(_minutes(a) <= now_minute < _minutes(b) for a, b in sessions.get(day, []))


_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def _hold(db: Session, row: Mt5Connection) -> None:
    """Lock the connection row at the database (a no-op on SQLite) and read it fresh."""
    db.execute(select(Mt5Connection.id).where(Mt5Connection.id == row.id).with_for_update()).all()
    db.refresh(row)


@contextmanager
def connection_lock(db: Session, row: Mt5Connection) -> Iterator[None]:
    """Two requests for one connection run one after the other, so two orders arriving together
    cannot both pass a limit: a lock in this process, and a row lock for several processes."""
    with _GUARD:
        lock = _LOCKS.setdefault(row.id, threading.Lock())
    with lock:
        _hold(db, row)
        yield


# ------------------------------------------------------------------ the checks


class _Checker:
    """Runs the checks of docs/29 section 12.3 in order and stops at the first that fails. Every
    check that ran, passed or not, is recorded with its outcome."""

    def __init__(
        self,
        db: Session,
        row: Mt5Connection,
        req: OrderRequest,
        now: datetime,
        source: str = SOURCE,
    ) -> None:
        self.db, self.row, self.req, self.now, self.source = db, row, req, now, source
        self.checks: list[dict[str, Any]] = []
        self.positions: list[dict[str, Any]] = list(row.positions_json or [])
        self.pendings: list[dict[str, Any]] = list(row.orders_json or [])
        # What the order will be, once resolved from the request and the terminal's state.
        self.symbol_name: str = req.symbol or ""
        self.side: str | None = req.side
        self.volume: Decimal | None = req.volume
        self.price: Decimal | None = req.price
        self.sl: Decimal | None = req.sl
        self.tp: Decimal | None = req.tp
        self.symbol: Mt5Symbol | None = None
        self.quote: dict[str, Any] | None = None

    # -- recording

    def passed(self, name: str, detail: str) -> None:
        self.checks.append({"name": name, "ok": True, "detail": detail})

    def need(self, name: str, ok: bool, good: str, bad: str) -> None:
        if not ok:
            raise Refused(name, bad)
        self.passed(name, good)

    # -- the run

    def run(self) -> None:
        self._gate()
        action = self.req.action
        if action in OPENING:
            self._opening()
        elif action == "modify_position":
            self._modify_position()
        elif action == "close_position":
            self._close_position()
        elif action == "modify_order":
            self._modify_order()
        else:
            self._cancel_order()

    def _gate(self) -> None:
        row = self.row
        self.need(
            "server_switch",
            get_settings().mt5_orders_enabled,
            "orders are switched on at the server",
            "orders are switched off at the server (MT5_ORDERS_ENABLED)",
        )
        if self.source.startswith(BOT_SOURCE):
            self.need(
                "bots_switch",
                get_settings().mt5_bots_enabled,
                "bots are switched on at the server",
                "bots are switched off at the server (MT5_BOTS_ENABLED)",
            )
            if self.req.action in OPENING and _takes_signals(self.db, self.source):
                # Only an entry: a close or a tighter stop is never held back by this switch.
                self.need(
                    "signals_switch",
                    get_settings().mt5_signals_enabled,
                    "outside signals are switched on at the server",
                    "outside signals are switched off at the server (MT5_SIGNALS_ENABLED)",
                )
        account = row.account_json
        self.need(
            "account_demo",
            account is not None and account.get("trade_mode") == "demo",
            "the account is a demo account",
            "the account is not a demo account; orders are never sent to one",
        )
        age = None if row.last_seen_at is None else self.now - as_utc(row.last_seen_at)
        self.need(
            "bridge_online",
            age is not None and age <= BRIDGE_FRESH,
            "the bridge checked in under 3 seconds ago",
            "the bridge has not checked in during the last 3 seconds",
        )
        terminal = row.terminal_json or {}
        self.need(
            "terminal_trading_allowed",
            terminal.get("connected") is True and terminal.get("trade_allowed") is True,
            "the terminal is connected and allows trading",
            "the terminal is not connected or does not allow trading (Algo Trading is off)",
        )
        trading = row.trading_json
        self.need(
            "bridge_trading_on",
            trading is not None and trading.get("allowed") is True,
            "the bridge has trading switched on",
            "the bridge has trading switched off (its InpAllowTrading input), or is too old to say",
        )

    # -- looking things up

    def _load_symbol(self, name: str) -> Mt5Symbol:
        found = self.db.scalar(
            select(Mt5Symbol).where(Mt5Symbol.connection_id == self.row.id, Mt5Symbol.name == name)
        )
        self.need(
            "symbol_known",
            found is not None and found.active,
            f"{name} is an active symbol",
            f"{name or 'the symbol'} is not an active symbol of this connection",
        )
        assert found is not None
        self.symbol_name = found.name
        self.symbol = found
        return found

    def _fresh_quote(self, sym: Mt5Symbol) -> dict[str, Decimal]:
        held = (self.row.quotes_json or {}).get(sym.name)
        received: datetime | None = None
        if held is not None:
            received = as_utc(datetime.fromisoformat(held["received_at"]))
        elif self.row.quote_json and self.row.quote_json.get("symbol") == sym.name:
            held, received = self.row.quote_json, self.row.last_seen_at
        ok = (
            held is not None and received is not None and self.now - as_utc(received) <= QUOTE_FRESH
        )
        self.need(
            "quote_fresh",
            ok,
            "the price was reported under 3 seconds ago",
            f"no price for {sym.name} was reported in the last 3 seconds (watch the symbol)",
        )
        assert held is not None
        if self.req.action in OPENING:
            age = quote_age(held.get("time_msc"), self.now)
            self.need(
                "quote_tick_fresh",
                age is None or age <= QUOTE_TICK_MAX,
                "the tick is under 10 seconds old",
                f"the last tick of {sym.name} is {0 if age is None else int(age.total_seconds())}"
                " seconds old (the market may be closed or the feed has stopped)",
            )
        return {"bid": Decimal(held["bid"]), "ask": Decimal(held["ask"])}

    def _in_flight(self, **match: int) -> list[Mt5Order]:
        stmt = select(Mt5Order).where(
            Mt5Order.connection_id == self.row.id, Mt5Order.status.in_(IN_FLIGHT)
        )
        for column, value in match.items():
            stmt = stmt.where(getattr(Mt5Order, column) == value)
        return list(self.db.scalars(stmt))

    def _exposure(self) -> tuple[int, Decimal]:
        """Open positions, pending orders and opening orders still on their way, as a count and
        in lots. An order that has finished but is not yet in the terminal's snapshot counts too."""
        count = len(self.positions) + len(self.pendings)
        lots = sum((Decimal(p["volume"]) for p in self.positions + self.pendings), ZERO)
        stmt = select(Mt5Order).where(
            Mt5Order.connection_id == self.row.id, Mt5Order.action.in_(OPENING)
        )
        seen = self.row.snapshot_at
        for order in self.db.scalars(stmt):
            waiting = order.status in IN_FLIGHT
            unseen = (
                order.status == "done"
                and order.finished_at is not None
                and seen is not None
                and as_utc(order.finished_at) > as_utc(seen)
            )
            if waiting or unseen:
                count += 1
                lots += order.volume or ZERO
        return count, lots

    # -- opening orders

    def _opening(self) -> None:
        req, row = self.req, self.row
        assert req.symbol is not None and req.side is not None and req.volume is not None
        self.need(
            "kill_switch",
            not row.risk_kill_switch,
            "the kill switch is off",
            "the kill switch is on; no new order is opened (closing and cancelling still work)",
        )
        sym = self._load_symbol(req.symbol)
        allowed = risk.allowed_symbols(self.db, row)
        self.need(
            "symbol_allowed",
            sym.name in allowed,
            f"{sym.name} is on the allowed list",
            f"{sym.name} is not on the allowed list (the watch list unless set)",
        )
        modes = TRADE_BUY if req.side == "buy" else TRADE_SELL
        self.need(
            "symbol_tradable",
            sym.trade_mode in modes,
            f"the broker allows a {req.side} on {sym.name}",
            f"the broker does not allow a {req.side} on {sym.name} (trade mode {sym.trade_mode})",
        )
        self.need(
            "trading_hours",
            in_session(sym.sessions_json, self.now),
            "the symbol is inside its trading hours",
            f"{sym.name} is outside its trading hours now",
        )
        quote = self._fresh_quote(sym)
        self._volume_checks(sym, req.volume)
        self._limits(req.volume)
        self._prices(sym, quote)
        self._daily_loss()

    def _volume_checks(self, sym: Mt5Symbol, volume: Decimal) -> None:
        ok = (
            sym.volume_min <= volume <= sym.volume_max
            and (volume - sym.volume_min) % sym.volume_step == 0
        )
        self.need(
            "volume_valid",
            ok,
            f"{_fmt(volume)} lots fits {_fmt(sym.volume_min)} to {_fmt(sym.volume_max)} "
            f"in steps of {_fmt(sym.volume_step)}",
            f"{_fmt(volume)} lots does not fit {_fmt(sym.volume_min)} to {_fmt(sym.volume_max)} "
            f"in steps of {_fmt(sym.volume_step)}",
        )

    def _limits(self, volume: Decimal) -> None:
        row = self.row
        self.need(
            "max_lots_per_order",
            volume <= row.risk_max_lots_per_order,
            f"{_fmt(volume)} lots is within {_fmt(row.risk_max_lots_per_order)} per order",
            f"{_fmt(volume)} lots is over the limit of "
            f"{_fmt(row.risk_max_lots_per_order)} per order",
        )
        count, lots = self._exposure()
        trading = row.trading_json or {}
        bridge_lots = Decimal(trading.get("max_lots_per_order", "0"))
        self.need(
            "bridge_max_lots",
            volume <= bridge_lots,
            f"within the bridge's own limit of {_fmt(bridge_lots)} lots per order",
            f"over the bridge's own limit of {_fmt(bridge_lots)} lots per order",
        )
        self.need(
            "max_open_positions",
            count + 1 <= row.risk_max_open_positions,
            f"{count} open or waiting; the limit is {row.risk_max_open_positions}",
            f"{count} positions and orders are open or waiting; the limit is "
            f"{row.risk_max_open_positions}",
        )
        bridge_positions = int(trading.get("max_open_positions", 0))
        self.need(
            "bridge_max_positions",
            count + 1 <= bridge_positions,
            f"within the bridge's own limit of {bridge_positions} positions",
            f"over the bridge's own limit of {bridge_positions} positions",
        )
        self.need(
            "max_total_lots",
            lots + volume <= row.risk_max_total_lots,
            f"{_fmt(lots + volume)} lots in total; the limit is {_fmt(row.risk_max_total_lots)}",
            f"{_fmt(lots)} lots are open or waiting; adding {_fmt(volume)} goes over the limit of "
            f"{_fmt(row.risk_max_total_lots)}",
        )

    def _digits_ok(self, sym: Mt5Symbol, *values: Decimal | None) -> None:
        extra = [
            v for v in values if v is not None and v != v.quantize(Decimal(1).scaleb(-sym.digits))
        ]
        self.need(
            "price_digits",
            not extra,
            f"prices have at most {sym.digits} decimals",
            f"{sym.name} prices have {sym.digits} decimals; "
            f"{_fmt(extra[0]) if extra else ''} has more",
        )

    def _stops(self, sym: Mt5Symbol, side: str, ref: Decimal, *, label: str) -> None:
        """Stop loss and take profit on the right side of `ref` and at least the broker's
        minimum distance (stops level) away."""
        gap = max(sym.stops_level * sym.point, sym.point)
        sl = self.sl if self.sl and self.sl > ZERO else None
        tp = self.tp if self.tp and self.tp > ZERO else None
        where = f"{label} {_fmt(ref)}, at least {_fmt(gap)} away"
        if sl is not None:
            good = sl <= ref - gap if side == "buy" else sl >= ref + gap
            self.need(
                "stop_loss_side",
                good,
                f"the stop loss {_fmt(sl)} is on the loss side of {where}",
                f"the stop loss {_fmt(sl)} must be {'below' if side == 'buy' else 'above'} {where}",
            )
        if tp is not None:
            good = tp >= ref + gap if side == "buy" else tp <= ref - gap
            self.need(
                "take_profit_side",
                good,
                f"the take profit {_fmt(tp)} is on the profit side of {where}",
                f"the take profit {_fmt(tp)} must be "
                f"{'above' if side == 'buy' else 'below'} {where}",
            )

    def _prices(self, sym: Mt5Symbol, quote: dict[str, Decimal]) -> None:
        req = self.req
        assert req.side is not None
        action, side = req.action, req.side
        self._digits_ok(sym, self.price, self.sl, self.tp)
        self.need(
            "stop_required",
            not self.row.risk_require_stop or (self.sl is not None and self.sl > ZERO),
            "a stop loss is set" if self.sl else "a stop loss is not required",
            "a stop loss is required for every order (risk setting)",
        )
        gap = max(sym.stops_level * sym.point, sym.point)
        bid, ask = quote["bid"], quote["ask"]
        if action == "market":
            self._stops(sym, side, bid if side == "buy" else ask, label="the market price")
            return
        assert req.price is not None
        price = req.price
        kind = f"{side} {action}"
        rules = {
            "buy limit": (price <= ask - gap, f"below the ask {_fmt(ask)}"),
            "sell limit": (price >= bid + gap, f"above the bid {_fmt(bid)}"),
            "buy stop": (price >= ask + gap, f"above the ask {_fmt(ask)}"),
            "sell stop": (price <= bid - gap, f"below the bid {_fmt(bid)}"),
        }
        good, where = rules[kind]
        self.need(
            "pending_price_side",
            good,
            f"the {kind} price {_fmt(price)} is {where}",
            f"a {kind} price must be {where}, at least {_fmt(gap)} away; {_fmt(price)} is not",
        )
        self._stops(sym, side, price, label="the order price")

    def _daily_loss(self) -> None:
        limit = risk.effective_loss_limit(self.row)
        loss = risk.loss_today(self.row)
        self.need(
            "daily_loss_limit",
            limit is not None and loss is not None and loss < limit,
            f"down {format(max(loss or ZERO, ZERO), 'f')} today; the limit is {limit}",
            "the daily loss limit is reached or cannot be measured: "
            f"down {None if loss is None else format(loss, 'f')} today, limit {limit}",
        )

    # -- changing and closing

    def _find(self, rows: list[dict[str, Any]], ticket: int | None, what: str) -> dict[str, Any]:
        found = next((r for r in rows if r["ticket"] == ticket), None)
        self.need(
            f"{what}_exists",
            found is not None,
            f"{what} {ticket} is open at the terminal",
            f"{what} {ticket} is not open at the terminal",
        )
        assert found is not None
        return found

    def _one_at_a_time(self, **match: int) -> None:
        busy = self._in_flight(**match)
        self.need(
            "no_duplicate",
            not busy,
            "no other order for it is on its way",
            f"another order for it is already {busy[0].status if busy else ''}",
        )

    def _modify_position(self) -> None:
        req = self.req
        pos = self._find(self.positions, req.position_ticket, "position")
        self.symbol_name, self.side = pos["symbol"], pos["side"]
        self._one_at_a_time(position_ticket=pos["ticket"])
        sym = self._load_symbol(pos["symbol"])
        self.sl = req.sl if req.sl is not None else Decimal(pos["sl"])
        self.tp = req.tp if req.tp is not None else Decimal(pos["tp"])
        changed = self.sl != Decimal(pos["sl"]) or self.tp != Decimal(pos["tp"])
        self.need(
            "changes_something",
            changed,
            "the stops differ from the current ones",
            "the stops are already these values",
        )
        self._digits_ok(sym, self.sl, self.tp)
        self.need(
            "stop_required",
            not self.row.risk_require_stop or self.sl > ZERO,
            "a stop loss stays set",
            "a stop loss is required; it cannot be removed (risk setting)",
        )
        if self.sl > ZERO or self.tp > ZERO:
            quote = self._fresh_quote(sym)
            side = pos["side"]
            self._stops(
                sym, side, quote["bid"] if side == "buy" else quote["ask"], label="the market price"
            )

    def _close_position(self) -> None:
        req = self.req
        pos = self._find(self.positions, req.position_ticket, "position")
        self.symbol_name = pos["symbol"]
        self.side = "sell" if pos["side"] == "buy" else "buy"
        self._one_at_a_time(position_ticket=pos["ticket"])
        sym = self._load_symbol(pos["symbol"])
        held = Decimal(pos["volume"])
        self.volume = req.volume if req.volume is not None else held
        volume = self.volume
        left = held - volume
        ok = (
            ZERO < volume <= held
            and (volume - sym.volume_min) % sym.volume_step == 0
            and volume >= sym.volume_min
            and (
                left == 0
                or (left >= sym.volume_min and (left - sym.volume_min) % sym.volume_step == 0)
            )
        )
        self.need(
            "close_volume",
            ok,
            f"closing {_fmt(volume)} of {_fmt(held)} lots leaves {_fmt(left)}",
            f"cannot close {_fmt(volume)} of {_fmt(held)} lots: the amount must fit the volume "
            f"step {_fmt(sym.volume_step)}, and what is left must be zero or at least "
            f"{_fmt(sym.volume_min)}",
        )

    def _modify_order(self) -> None:
        req = self.req
        order = self._find(self.pendings, req.order_ticket, "order")
        self.symbol_name = order["symbol"]
        kind = order["type"]
        self.need(
            "order_kind",
            kind in ("buy_limit", "sell_limit", "buy_stop", "sell_stop"),
            f"a {kind} order can be changed",
            f"a {kind} order cannot be changed here",
        )
        self.side = "buy" if kind.startswith("buy") else "sell"
        self._one_at_a_time(order_ticket=order["ticket"])
        sym = self._load_symbol(order["symbol"])
        self.price = req.price if req.price is not None else Decimal(order["price"])
        self.sl = req.sl if req.sl is not None else Decimal(order["sl"])
        self.tp = req.tp if req.tp is not None else Decimal(order["tp"])
        changed = (self.price, self.sl, self.tp) != (
            Decimal(order["price"]),
            Decimal(order["sl"]),
            Decimal(order["tp"]),
        )
        self.need(
            "changes_something",
            changed,
            "the order differs from what is open",
            "the order already has these values",
        )
        self.volume = Decimal(order["volume"])
        self._digits_ok(sym, self.price, self.sl, self.tp)
        self.need(
            "stop_required",
            not self.row.risk_require_stop or self.sl > ZERO,
            "a stop loss stays set",
            "a stop loss is required; it cannot be removed (risk setting)",
        )
        quote = self._fresh_quote(sym)
        bid, ask = quote["bid"], quote["ask"]
        gap = max(sym.stops_level * sym.point, sym.point)
        price = self.price
        rules = {
            "buy_limit": (price <= ask - gap, f"below the ask {_fmt(ask)}"),
            "sell_limit": (price >= bid + gap, f"above the bid {_fmt(bid)}"),
            "buy_stop": (price >= ask + gap, f"above the ask {_fmt(ask)}"),
            "sell_stop": (price <= bid - gap, f"below the bid {_fmt(bid)}"),
        }
        good, where = rules[kind]
        self.need(
            "pending_price_side",
            good,
            f"the price {_fmt(price)} is {where}",
            f"the price must be {where}, at least {_fmt(gap)} away; {_fmt(price)} is not",
        )
        self._stops(sym, self.side, price, label="the order price")

    def _cancel_order(self) -> None:
        order = self._find(self.pendings, self.req.order_ticket, "order")
        self.symbol_name = order["symbol"]
        self.volume = Decimal(order["volume"])
        self._one_at_a_time(order_ticket=order["ticket"])


# ------------------------------------------------------------------ placing an order


def _takes_signals(db: Session, source: str) -> bool:
    """Whether the order comes from a bot whose entries are outside signals (D155)."""
    found = db.scalar(
        select(Mt5Deployment.signal_source).where(Mt5Deployment.id == source[len(BOT_SOURCE) :])
    )
    return found == "external"


def _short(text: str, limit: int = 200) -> str:
    return text[:limit]


def place(
    db: Session,
    row: Mt5Connection,
    req: OrderRequest,
    now: datetime | None = None,
    source: str = SOURCE,
) -> Mt5Order:
    """Check an order and store it: `queued` when every check passed, else `rejected` with the
    reason and the checks that ran. A rejected order is never sent. The one function every order
    goes through, a manual one and a bot's alike; `source` is "manual" or "bot:<deployment id>"."""
    moment = now or now_utc()
    with connection_lock(db, row):
        sweep(db, row, moment)
        _hold(db, row)
        checker = _Checker(db, row, req, moment, source)
        reason = ""
        try:
            checker.run()
        except Refused as refusal:
            checker.checks.append({"name": refusal.name, "ok": False, "detail": refusal.detail})
            reason = _short(f"{refusal.name}: {refusal.detail}")
        order_id = uuid.uuid4().hex
        order = Mt5Order(
            id=order_id,
            connection_id=row.id,
            source=source,
            action=req.action,
            symbol=checker.symbol_name,
            side=checker.side,
            volume=checker.volume,
            price=checker.price,
            sl=checker.sl,
            tp=checker.tp,
            deviation_points=req.deviation_points,
            position_ticket=req.position_ticket,
            order_ticket=req.order_ticket,
            tag=tag_for(order_id),
            status="rejected" if reason else "queued",
            reason=reason,
            checks_json=checker.checks,
            expires_at=moment + ORDER_TTL,
            created_at=moment,
            finished_at=moment if reason else None,
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return order


def app_resting(db: Session, row: Mt5Connection) -> list[tuple[dict[str, Any], Mt5Order]]:
    """The pending orders at the terminal that this app put there, each with the order that did,
    found by the tag in its comment. An order placed in the terminal has no tag of ours."""
    tagged = []
    for pending in row.orders_json or []:
        found = TAG.search(str(pending.get("comment") or ""))
        if found is not None:
            tagged.append((pending, found[0]))
    if not tagged:
        return []
    ours = db.scalars(
        select(Mt5Order).where(
            Mt5Order.connection_id == row.id,
            Mt5Order.action.in_(PENDING),
            Mt5Order.tag.in_([tag for _, tag in tagged]),
        )
    )
    by_tag = {order.tag: order for order in ours}
    return [(pending, by_tag[tag]) for pending, tag in tagged if tag in by_tag]


def gates_open(db: Session, row: Mt5Connection, now: datetime) -> bool:
    """Whether a manual order could reach the terminal now: the checks every order starts with.
    Nothing is stored, so it can be asked at every check-in."""
    checker = _Checker(db, row, OrderRequest(action="cancel_order"), now, SOURCE)
    try:
        checker._gate()
    except Refused:
        return False
    return True


def cancel_order(db: Session, row: Mt5Connection, ticket: int, now: datetime | None) -> Mt5Order:
    """Cancel one pending order, as the owner: a bots switch must not keep a halted bot's order
    waiting at the broker."""
    return place(db, row, OrderRequest(action="cancel_order", order_ticket=ticket), now)


def close_all(db: Session, row: Mt5Connection, now: datetime | None = None) -> list[Mt5Order]:
    """Cancel every resting order this app placed, so that none fills behind the closes, then one
    close order per open position. Each goes through the same checks."""
    tickets = [p["ticket"] for p in (row.positions_json or [])]
    cancels = [cancel_order(db, row, pending["ticket"], now) for pending, _ in app_resting(db, row)]
    return cancels + [
        place(db, row, OrderRequest(action="close_position", position_ticket=ticket), now)
        for ticket in tickets
    ]


# ------------------------------------------------------------------ moving orders along


def _finish(
    db: Session,
    order: Mt5Order,
    status: str,
    reason: str,
    now: datetime,
    expected: tuple[str, ...] | None = None,
    **extra: Any,
) -> bool:
    """Move an order out of `expected` (its status as last read, unless given) with one
    conditional UPDATE ... WHERE id AND status. When another request moved it first, nothing is
    written, the order is read again and False is returned: a sweep never overwrites an order a
    check-in has just delivered, and a late `unknown` never overwrites a recorded result."""
    states = expected or (order.status,)
    moved = cast(
        CursorResult[Any],
        db.execute(
            update(Mt5Order)
            .where(Mt5Order.id == order.id, Mt5Order.status.in_(states))
            .values(status=status, reason=_short(reason), finished_at=now, **extra)
            .execution_options(synchronize_session=False)
        ),
    )
    db.refresh(order)
    return moved.rowcount == 1


def _mark_unknown(db: Session, order: Mt5Order, reason: str, **extra: Any) -> bool:
    """`sent` to `unknown` (not final, so no finish time), only while it is still `sent`."""
    moved = cast(
        CursorResult[Any],
        db.execute(
            update(Mt5Order)
            .where(Mt5Order.id == order.id, Mt5Order.status == "sent")
            .values(status="unknown", reason=_short(reason), **extra)
            .execution_options(synchronize_session=False)
        ),
    )
    db.refresh(order)
    return moved.rowcount == 1


def cancel_queue_if_offline(
    db: Session, row: Mt5Connection, previous_seen: datetime | None, now: datetime
) -> None:
    """The bridge is back after a gap: orders queued meanwhile are cancelled, never replayed."""
    if previous_seen is not None and now - as_utc(previous_seen) <= BRIDGE_FRESH:
        return
    for order in db.scalars(
        select(Mt5Order).where(Mt5Order.connection_id == row.id, Mt5Order.status == "queued")
    ).all():
        _finish(
            db,
            order,
            "cancelled",
            "the bridge was offline; nothing is replayed",
            now,
            expected=("queued",),
        )
    db.commit()


def sweep(db: Session, row: Mt5Connection, now: datetime) -> None:
    """Queued orders past their expiry are expired (cancelled when the bridge has not checked in
    since they were made); sent orders with no result after 10 seconds become unknown. Every
    change is conditional on the status the order had when it was read."""
    stmt = select(Mt5Order).where(
        Mt5Order.connection_id == row.id, Mt5Order.status.in_(("queued", "sent"))
    )
    for order in db.scalars(stmt).all():
        if order.status == "queued" and as_utc(order.expires_at) <= now:
            offline = row.last_seen_at is None or as_utc(row.last_seen_at) <= as_utc(
                order.created_at
            )
            if offline:
                _finish(
                    db,
                    order,
                    "cancelled",
                    "the bridge was offline; nothing is replayed",
                    now,
                    expected=("queued",),
                )
            else:
                _finish(
                    db,
                    order,
                    "expired",
                    "too old when the bridge came for it; not sent",
                    now,
                    expected=("queued",),
                )
        elif order.status == "sent" and order.sent_at is not None:
            if now - as_utc(order.sent_at) > UNKNOWN_AFTER:
                _mark_unknown(
                    db,
                    order,
                    "no result within 10 seconds; settled from the terminal's later reports",
                )
    db.commit()


def regate(db: Session, row: Mt5Connection, order: Mt5Order) -> str | None:
    """The gates again, at the moment an order is put into a reply (it may have waited a while
    since `place`): demo account, server switch, and for an opening order the kill switch and,
    for a bot's order, a deployment that is still running. The reason, or None to deliver."""
    account = row.account_json
    if account is None or account.get("trade_mode") != "demo":
        return "the account is not a demo account; the order was not delivered"
    settings = get_settings()
    if not settings.mt5_orders_enabled:
        return "orders are switched off at the server; the order was not delivered"
    if order.action in OPENING:
        killed = db.scalar(select(Mt5Connection.risk_kill_switch).where(Mt5Connection.id == row.id))
        if killed:
            return "the kill switch is on; the opening order was not delivered"
        if order.source.startswith(BOT_SOURCE):
            if not settings.mt5_bots_enabled:
                return "bots are switched off at the server; the order was not delivered"
            status = db.scalar(
                select(Mt5Deployment.status).where(
                    Mt5Deployment.id == order.source[len(BOT_SOURCE) :]
                )
            )
            if status != "running":
                return "the bot is no longer running; its entry was not delivered"
            if _takes_signals(db, order.source) and not settings.mt5_signals_enabled:
                return "outside signals are switched off at the server; the entry was not delivered"
    return None


def hand_out(db: Session, row: Mt5Connection, now: datetime) -> list[dict[str, Any]]:
    """Queued orders for the check-in reply. `now` is the time the reply is built. An order with
    less than 1.5 seconds left is expired, one that fails the gates again is cancelled, and every
    other is marked `sent` by a conditional update before it is returned, so it is delivered at
    most once even when two check-ins race."""
    sweep(db, row, now)
    queued = list(
        db.scalars(
            select(Mt5Order)
            .where(Mt5Order.connection_id == row.id, Mt5Order.status == "queued")
            .order_by(Mt5Order.created_at)
            .limit(HAND_OUT_MAX)
        )
    )
    out: list[dict[str, Any]] = []
    for order in queued:
        if as_utc(order.expires_at) - now < MIN_LEFT:
            _finish(
                db,
                order,
                "expired",
                "less than 1.5 seconds left when the bridge came for it; not sent",
                now,
                expected=("queued",),
            )
            continue
        refusal = regate(db, row, order)
        if refusal is not None:
            _finish(db, order, "cancelled", refusal, now, expected=("queued",))
            continue
        claimed = cast(
            CursorResult[Any],
            db.execute(
                update(Mt5Order)
                .where(Mt5Order.id == order.id, Mt5Order.status == "queued")
                .values(status="sent", sent_at=now)
                .execution_options(synchronize_session=False)
            ),
        )
        if claimed.rowcount == 1:
            out.append(_for_bridge(db, row, order, now))
    db.commit()
    return out


def _for_bridge(db: Session, row: Mt5Connection, order: Mt5Order, now: datetime) -> dict[str, Any]:
    sym = db.scalar(
        select(Mt5Symbol).where(Mt5Symbol.connection_id == row.id, Mt5Symbol.name == order.symbol)
    )
    digits = sym.digits if sym else 8
    left = int((as_utc(order.expires_at) - now).total_seconds() * 1000)
    return {
        "id": order.id,
        "action": order.action,
        "symbol": order.symbol,
        "side": order.side,
        "volume": None if order.volume is None else _fmt(order.volume),
        "price": _price_text(order.price, digits),
        "sl": _price_text(order.sl, digits),
        "tp": _price_text(order.tp, digits),
        "deviation_points": order.deviation_points,
        "position_ticket": order.position_ticket,
        "order_ticket": order.order_ticket,
        "comment": order.tag,
        "expires_in_ms": max(1, left),
    }


# ------------------------------------------------------------------ results


def record_result(
    db: Session,
    row: Mt5Connection,
    raw: dict[str, Any],
    now: datetime | None = None,
) -> tuple[Mt5Order, bool]:
    """The bridge's report for one order. Idempotent on the order id: a report for an order that
    has finished changes nothing and is acknowledged. An `unknown` order is settled by a late
    result. Returns the order and whether this was a repeat."""
    moment = now or now_utc()
    order_id = clean.text(raw.get("id"), "id", 64)
    order = db.get(Mt5Order, order_id)
    if order is None or order.connection_id != row.id:
        raise NotFoundError("order not found", details={"id": order_id})
    if order.status in MT5_ORDER_FINAL:
        return order, True
    if order.status == "queued":
        raise OrderNotSent("that order was never handed to the bridge")
    try:
        parsed = _read_result(raw)
    except ValidationError as problem:
        # The order is ours, so a report that cannot be read must not make the bridge send it
        # again for ever: keep what it said, trimmed, and let the later reports settle the order.
        shown = clean.text(json.dumps(raw, default=str), "result", RAW_KEPT)
        _mark_unknown(
            db,
            order,
            "the bridge's result could not be read",
            broker_message=_short(f"unreadable result ({problem.message}): {shown}"),
        )
        db.commit()
        return order, False
    if parsed["outcome"] == "rejected" and parsed["retcode"] in UNCLEAR_RETCODES:
        _mark_unknown(
            db,
            order,
            f"the broker did not say what happened (retcode {parsed['retcode']}); "
            "checking the terminal",
            retcode=parsed["retcode"],
            broker_message=parsed["message"],
        )
        db.commit()
        return order, False
    moved = _finish(
        db,
        order,
        OUTCOMES[parsed["outcome"]],
        parsed["message"] or parsed["outcome"],
        moment,
        expected=("sent", "unknown"),
        retcode=parsed["retcode"],
        broker_message=parsed["message"],
        result_order_ticket=parsed["order_ticket"] or None,
        result_deal_ticket=parsed["deal_ticket"] or None,
        fill_price=parsed["price"] if parsed["price"] > ZERO else None,
        filled_volume=parsed["volume"] if parsed["volume"] > ZERO else None,
        bridge_time_msc=parsed["time_msc"] or None,
    )
    db.commit()
    return order, not moved


def _read_result(raw: dict[str, Any]) -> dict[str, Any]:
    outcome = raw.get("outcome")
    if outcome not in OUTCOMES:
        raise ValidationError(f"outcome must be one of {', '.join(OUTCOMES)}")
    return {
        "outcome": outcome,
        "retcode": clean.whole(raw.get("retcode", 0), "retcode", 0, 2_000_000_000),
        "message": clean.text(raw.get("message", ""), "message", 200),
        "order_ticket": clean.whole(raw.get("order_ticket", 0), "order_ticket"),
        "deal_ticket": clean.whole(raw.get("deal_ticket", 0), "deal_ticket"),
        "price": Decimal(clean.amount(raw.get("price", "0"), "price")),
        "volume": Decimal(clean.amount(raw.get("volume", "0"), "volume")),
        "time_msc": clean.whole(raw.get("time_msc", 0), "time_msc"),
    }


def settle_unknown(db: Session, row: Mt5Connection, now: datetime) -> None:
    """Settle `unknown` orders from what the terminal reports later: the order's tag in the
    comments of positions, pending orders and deals, or the state a change should have produced.
    The order is never sent again. With no trace after a minute and the deals in step, it was not
    carried out."""
    pending = list(
        db.scalars(
            select(Mt5Order).where(Mt5Order.connection_id == row.id, Mt5Order.status == "unknown")
        )
    )
    if not pending:
        return
    in_step = row.deals_total is not None and row.deals_total == account_data.stored_deals(db, row)
    positions, orders = list(row.positions_json or []), list(row.orders_json or [])
    for order in pending:
        found = _trace(db, row, order, positions, orders, in_step)
        if found is not None:
            _finish(
                db,
                order,
                "done",
                found["why"],
                now,
                expected=("unknown",),
                retcode=None,
                broker_message="settled from the terminal's later reports",
                result_order_ticket=found.get("order_ticket"),
                result_deal_ticket=found.get("deal_ticket"),
                fill_price=found.get("price"),
                filled_volume=found.get("volume"),
            )
        elif in_step and order.sent_at is not None and now - as_utc(order.sent_at) > GIVE_UP_AFTER:
            _finish(
                db,
                order,
                "expired",
                "no trace at the broker a minute after sending; it was not carried out",
                now,
                expected=("unknown",),
            )
    db.commit()


def _same(a: Decimal | None, text: str) -> bool:
    return a is not None and Decimal(text) == a


def _trace(
    db: Session,
    row: Mt5Connection,
    order: Mt5Order,
    positions: list[dict[str, Any]],
    pendings: list[dict[str, Any]],
    in_step: bool = True,
) -> dict[str, Any] | None:
    tag = order.tag
    action = order.action
    if action in ("market", "limit", "stop", "close_position"):
        deal = db.scalar(
            select(Mt5Deal)
            .where(Mt5Deal.connection_id == row.id, Mt5Deal.comment.contains(tag))
            .order_by(Mt5Deal.time_msc)
        )
        if deal is not None:
            return {
                "why": "found in the account history by its tag",
                "order_ticket": deal.order_ticket,
                "deal_ticket": deal.ticket,
                "price": deal.price,
                "volume": deal.volume,
            }
        position = next((p for p in positions if tag in p["comment"]), None)
        if position is not None:
            return {
                "why": "found among the open positions by its tag",
                "price": Decimal(position["price_open"]),
                "volume": Decimal(position["volume"]),
            }
        waiting = next((o for o in pendings if tag in o["comment"]), None)
        if waiting is not None:
            return {
                "why": "found among the pending orders by its tag",
                "order_ticket": waiting["ticket"],
                "price": Decimal(waiting["price"]),
                "volume": Decimal(waiting["volume"]),
            }
        return None
    if action == "modify_position":
        position = next((p for p in positions if p["ticket"] == order.position_ticket), None)
        if position and _same(order.sl, position["sl"]) and _same(order.tp, position["tp"]):
            return {"why": "the position now has the requested stops"}
        return None
    if action == "modify_order":
        waiting = next((o for o in pendings if o["ticket"] == order.order_ticket), None)
        if (
            waiting
            and _same(order.price, waiting["price"])
            and _same(order.sl, waiting["sl"])
            and _same(order.tp, waiting["tp"])
        ):
            return {"why": "the pending order now has the requested values"}
        return None
    # cancel_order: the pending order being gone is not enough, it may have filled instead. Settle
    # as cancelled only when the account's deals (complete) show no fill for that order.
    if any(o["ticket"] == order.order_ticket for o in pendings):
        return None
    fill = db.scalar(
        select(Mt5Deal)
        .where(Mt5Deal.connection_id == row.id, Mt5Deal.order_ticket == order.order_ticket)
        .order_by(Mt5Deal.time_msc)
    )
    if fill is not None:
        return {
            "why": "the pending order had filled before the cancel; it was not cancelled",
            "order_ticket": fill.order_ticket,
            "deal_ticket": fill.ticket,
            "price": fill.price,
            "volume": fill.volume,
        }
    if not in_step:
        return None
    return {"why": "the pending order is gone and the deals show no fill: it was cancelled"}


# ------------------------------------------------------------------ reading


def _digits_for(db: Session, row: Mt5Connection, names: set[str]) -> dict[str, int]:
    if not names:
        return {}
    found = db.execute(
        select(Mt5Symbol.name, Mt5Symbol.digits).where(
            Mt5Symbol.connection_id == row.id, Mt5Symbol.name.in_(names)
        )
    )
    return {name: digits for name, digits in found}


def _iso(value: datetime | None) -> str | None:
    return None if value is None else as_utc(value).isoformat()


def to_public(order: Mt5Order, digits: int | None = None) -> dict[str, Any]:
    places = 8 if digits is None else digits
    latency = (
        None
        if order.finished_at is None
        else int((as_utc(order.finished_at) - as_utc(order.created_at)).total_seconds() * 1000)
    )
    return {
        "id": order.id,
        "connection_id": order.connection_id,
        "source": order.source,
        "action": order.action,
        "symbol": order.symbol,
        "side": order.side,
        "volume": None if order.volume is None else _fmt(order.volume),
        "price": _price_text(order.price, places),
        "sl": _price_text(order.sl, places),
        "tp": _price_text(order.tp, places),
        "deviation_points": order.deviation_points,
        "position_ticket": order.position_ticket,
        "order_ticket": order.order_ticket,
        "comment": order.tag,
        "status": order.status,
        "reason": order.reason,
        "checks": order.checks_json,
        "result": {
            "retcode": order.retcode,
            "message": order.broker_message,
            "order_ticket": order.result_order_ticket,
            "deal_ticket": order.result_deal_ticket,
            "price": _price_text(order.fill_price, places),
            "volume": None if order.filled_volume is None else _fmt(order.filled_volume),
            "bridge_time_msc": order.bridge_time_msc,
        },
        "created_at": _iso(order.created_at),
        "sent_at": _iso(order.sent_at),
        "finished_at": _iso(order.finished_at),
        "expires_at": _iso(order.expires_at),
        "took_ms": latency,
    }


def public_many(db: Session, row: Mt5Connection, orders: list[Mt5Order]) -> list[dict[str, Any]]:
    digits = _digits_for(db, row, {o.symbol for o in orders})
    return [to_public(o, digits.get(o.symbol)) for o in orders]


def list_orders(
    db: Session,
    row: Mt5Connection,
    *,
    status: str | None,
    symbol: str | None,
    action: str | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    sweep(db, row, now or now_utc())
    stmt = select(Mt5Order).where(Mt5Order.connection_id == row.id)
    if status is not None:
        stmt = stmt.where(Mt5Order.status == status)
    if symbol is not None:
        stmt = stmt.where(Mt5Order.symbol == symbol)
    if action is not None:
        stmt = stmt.where(Mt5Order.action == action)
    if start is not None:
        stmt = stmt.where(Mt5Order.created_at >= start)
    if end is not None:
        stmt = stmt.where(Mt5Order.created_at <= end)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(Mt5Order.created_at.desc(), Mt5Order.id).limit(limit).offset(offset)
        )
    )
    return {"items": public_many(db, row, rows), "total": total}


def get_order(db: Session, row: Mt5Connection, order_id: str) -> dict[str, Any]:
    sweep(db, row, now_utc())
    order = db.get(Mt5Order, order_id)
    if order is None or order.connection_id != row.id:
        raise NotFoundError("order not found", details={"id": order_id})
    return public_many(db, row, [order])[0]
