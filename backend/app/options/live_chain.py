"""Option chain from real data (D61, D82, D83, I-2F). Nothing is estimated.

Spot is the live index quote; when there is none yet the index is subscribed on demand and one
REST quote is asked for, and the latest stored live bar is the last resort. Premium, bid and ask
of each real contract are the newer of its live quote (stream or REST) and its stored snapshot.
Contracts the stream cannot hold (subscription cap) are filled by a few REST quotes per request
inside a time and rate budget. IV is solved from the mid of a usable quote (fresh, two-sided,
spread inside the fill limit) and is left empty otherwise, with no model fallback. Delta and the
other Greeks follow from that IV, so they are empty too when there is no usable quote. A missing
value is None, never zero.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.core.time import as_utc
from app.db.models import Candle, Instrument, LiveQuoteSnapshot
from app.fno.rates import dividend_yield, rate, risk_free_rate
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.fno.underlyings import get_underlying, require_strike_step
from app.live.fills import FillQuote, option_fill_price
from app.live.quote_subscriptions import QuoteSubscriptionManager
from app.live.quotes import Quote, QuoteBook, QuoteRules
from app.options.pricer import year_fraction
from app.options.pricing import Greeks, Right, greeks, implied_vol
from app.options.selection import atm_strike, format_strike

TWO = Decimal(2)
CHAIN_HOLDER = "option-chain"  # one chain screen at a time holds its keys (I-2F item 5)
REST_PER_REQUEST = 10  # REST quotes one chain request may ask for
REST_PER_MINUTE = 60  # of the client's 200 a minute (docs/20 s2.4), so other reads keep room
REST_SECONDS = 3.0  # wall time one chain request may spend on REST quotes


class RestBudget:
    """A non-blocking sliding window of REST quote calls shared by every chain request: when it
    is used up the call is skipped (the leg stays empty), never queued behind the limiter."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self._clock = clock
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = self._clock()
            while self._calls and now - self._calls[0] >= 60.0:
                self._calls.popleft()
            if len(self._calls) >= self.per_minute:
                return False
            self._calls.append(now)
            return True


CHAIN_REST_BUDGET = RestBudget(REST_PER_MINUTE)


@dataclass
class LiveQuotes:
    """The live quote book and the ways to fill it, handed in by the API. Without it the chain
    reads stored data only."""

    quotes: QuoteBook
    exchange_of: Callable[[Instrument], str]
    pull: Callable[[str, str, datetime], Quote | None] | None = None
    subscriptions: QuoteSubscriptionManager | None = None
    holder: str = CHAIN_HOLDER
    budget: RestBudget = field(default_factory=lambda: CHAIN_REST_BUDGET)
    per_request: int = REST_PER_REQUEST
    max_seconds: float = REST_SECONDS
    clock: Callable[[], float] = time.monotonic
    rest_calls: int = 0
    rest_error: str | None = None
    held: int = 0
    refused: list[tuple[str, str]] = field(default_factory=list)
    _started: float | None = None

    def key(self, instrument: Instrument) -> tuple[str, str]:
        return (self.exchange_of(instrument), instrument.instrument_token or "")

    def get(self, instrument: Instrument) -> Quote | None:
        if not instrument.instrument_token:
            return None
        return self.quotes.get(*self.key(instrument))

    def subscribe(self, instrument: Instrument) -> None:
        if self.subscriptions is None or not instrument.instrument_token:
            return
        exchange, token = self.key(instrument)
        try:
            self.subscriptions.acquire(exchange, token, self.holder)
        except ValidationError:
            self.refused.append((exchange.upper(), token))

    def hold(self, instruments: list[Instrument]) -> None:
        """Hold exactly these keys for the chain, in priority order; the rest are refused."""
        if self.subscriptions is None:
            return
        keys = [self.key(i) for i in instruments if i.instrument_token]
        held, refused = self.subscriptions.hold(self.holder, keys)
        self.held, self.refused = len(held), refused

    def pull_quote(self, instrument: Instrument, now: datetime) -> Quote | None:
        """One timed REST quote, inside the per-request, per-minute and wall-time budgets. A
        failure stops further REST calls in this request; the leg stays empty."""
        if self.pull is None or self.rest_error is not None or not instrument.instrument_token:
            return None
        if self._started is None:
            self._started = self.clock()
        if self.rest_calls >= self.per_request or self.clock() - self._started > self.max_seconds:
            return None
        if not self.budget.take():
            return None
        self.rest_calls += 1
        try:
            return self.pull(*self.key(instrument), now)
        except Exception as exc:  # a refused or failed call leaves the leg empty, never a 500
            message = getattr(exc, "message", None)
            self.rest_error = message if isinstance(message, str) else type(exc).__name__
            return None


@dataclass(frozen=True)
class LiveChainRow:
    symbol: str
    right: Right
    strike: Decimal
    premium: Decimal | None
    bid: Decimal | None
    ask: Decimal | None
    oi: Decimal | None
    iv: Decimal | None
    greeks: Greeks | None
    quote_at: datetime | None
    usable: bool  # the quote passed the fill rules, so IV and Greeks come from it
    oi_change: Decimal | None = None  # since the previous close, only when the quote says it
    quote_age_seconds: float | None = None
    quote_source: str | None = None  # "live" (stream or REST quote) | "stored" | None

    def to_json(self) -> dict[str, str | bool | float | None]:
        def text(value: Decimal | None) -> str | None:
            return None if value is None else str(value)

        g = self.greeks
        return {
            "symbol": self.symbol,
            "right": self.right,
            "strike": format_strike(self.strike),
            "premium": text(self.premium),
            "bid": text(self.bid),
            "ask": text(self.ask),
            "oi": text(self.oi),
            "oi_change": text(self.oi_change),
            "iv": text(self.iv),
            "delta": text(None if g is None else g.delta),
            "gamma": text(None if g is None else g.gamma),
            "theta": text(None if g is None else g.theta),
            "vega": text(None if g is None else g.vega),
            "quote_at": None if self.quote_at is None else self.quote_at.isoformat(),
            "quote_age_seconds": self.quote_age_seconds,
            "quote_source": self.quote_source,
            "usable": self.usable,
        }


@dataclass(frozen=True)
class LiveChain:
    underlying: str
    expiry: date
    spot: Decimal
    spot_at: datetime
    strike_step: Decimal
    atm: Decimal
    rows: list[LiveChainRow]
    put_call_ratio: Decimal | None = None
    max_pain: Decimal | None = None
    futures_price: Decimal | None = None
    spot_source: str = "stored"  # "live" (stream or REST quote) | "stored" (live index bar)
    futures_symbol: str | None = None
    futures_expiry: date | None = None
    subscribed: int = 0  # keys the chain holds on the stream
    refused: int = 0  # keys the stream cap refused; these legs are REST-filled when budget allows
    rest_calls: int = 0
    rest_error: str | None = None


def live_expiries(db: Session, underlying: str, today: date) -> list[date]:
    """Expiries of the listed real option contracts for the underlying, from `today` on."""
    rows = db.scalars(
        select(Instrument.expiry_date)
        .where(
            Instrument.segment == "OPT",
            Instrument.underlying_symbol == underlying,
            Instrument.data_source == SCRIP_MASTER_SOURCE,
            Instrument.active.is_(True),
            Instrument.expiry_date >= today,
        )
        .distinct()
        .order_by(Instrument.expiry_date)
    ).all()
    return [day for day in rows if day is not None]


def _latest_spot(db: Session, underlying: str, now: datetime) -> tuple[Decimal, datetime] | None:
    """Latest stored 1m bar of the live index. Read only: the index row is never created here."""
    index = db.scalar(
        select(Instrument).where(
            Instrument.symbol == f"{underlying}-LIVE", Instrument.data_source == REAL_LIVE_SOURCE
        )
    )
    if index is None:
        return None
    bar = db.scalar(
        select(Candle)
        .where(
            Candle.instrument_id == index.id,
            Candle.timeframe == "1m",
            Candle.ts_utc <= as_utc(now),
        )
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )
    return None if bar is None else (bar.close, as_utc(bar.ts_utc))


def _spot_instrument(db: Session, underlying: str) -> Instrument | None:
    """The underlying's spot instrument from the contract files, if it has a broker token."""
    entry = get_underlying(db, underlying)
    if entry is None or entry.spot_instrument_id is None:
        return None
    spot = db.get(Instrument, entry.spot_instrument_id)
    return spot if spot is not None and spot.instrument_token else None


def _live_spot(
    db: Session, underlying: str, now: datetime, live: LiveQuotes | None
) -> tuple[Decimal, datetime] | None:
    """The index quote: from the book, else subscribe it and ask one REST quote (I-2F item 1)."""
    if live is None:
        return None
    index = _spot_instrument(db, underlying)
    if index is None:
        return None
    quote = live.get(index)
    if quote is None or quote.ltp is None:
        live.subscribe(index)
        quote = live.pull_quote(index, now) or live.get(index)
    if quote is None or quote.ltp is None:
        return None
    return quote.ltp, as_utc(quote.received_at)


def _nearest_future(db: Session, underlying: str, expiry: date) -> Instrument | None:
    """The nearest listed future expiring on or after the option expiry (I-2F item 2): a weekly
    option is shown against the monthly future."""
    return db.scalar(
        select(Instrument)
        .where(
            Instrument.underlying_symbol == underlying,
            Instrument.segment == "FUT",
            Instrument.data_source == SCRIP_MASTER_SOURCE,
            Instrument.active.is_(True),
            Instrument.expiry_date >= expiry,
        )
        .order_by(Instrument.expiry_date)
        .limit(1)
    )


def _latest_quote(db: Session, instrument_id: str, now: datetime) -> LiveQuoteSnapshot | None:
    return db.scalar(
        select(LiveQuoteSnapshot)
        .where(
            LiveQuoteSnapshot.instrument_id == instrument_id,
            LiveQuoteSnapshot.ts_utc <= as_utc(now),
        )
        .order_by(LiveQuoteSnapshot.ts_utc.desc())
        .limit(1)
    )


def _latest_oi(db: Session, instrument_id: str, now: datetime) -> Decimal | None:
    return db.scalar(
        select(Candle.open_interest)
        .where(
            Candle.instrument_id == instrument_id,
            Candle.open_interest.is_not(None),
            Candle.ts_utc <= as_utc(now),
        )
        .order_by(Candle.ts_utc.desc())
        .limit(1)
    )


def _decimal_attr(quote: Quote, name: str) -> Decimal | None:
    value = getattr(quote, name, None)
    return value if isinstance(value, Decimal) else None


def oi_change(quote: Quote | None) -> Decimal | None:
    """Change in open interest since the previous close, only from what the quote carries: an
    explicit change, or current minus previous OI. None when the quote does not say (I-2F 3)."""
    if quote is None:
        return None
    change = _decimal_attr(quote, "oi_change")
    if change is not None:
        return change
    previous = _decimal_attr(quote, "prev_open_interest")
    if previous is None or quote.open_interest is None:
        return None
    return quote.open_interest - previous


def _has_price(quote: Quote | None) -> bool:
    return quote is not None and (
        quote.ltp is not None or quote.bid is not None or quote.ask is not None
    )


@dataclass(frozen=True)
class _LegQuote:
    ltp: Decimal | None
    bid: Decimal | None
    ask: Decimal | None
    at: datetime | None
    source: str


def _leg_quote(live_quote: Quote | None, snapshot: LiveQuoteSnapshot | None) -> _LegQuote | None:
    """The newer of the live quote and the stored snapshot."""
    stored = None
    if snapshot is not None:
        at = None if snapshot.quote_at_utc is None else as_utc(snapshot.quote_at_utc)
        stored = _LegQuote(snapshot.ltp, snapshot.bid, snapshot.ask, at, "stored")
    if live_quote is None or not _has_price(live_quote):
        return stored
    live = _LegQuote(
        live_quote.ltp, live_quote.bid, live_quote.ask, as_utc(live_quote.received_at), "live"
    )
    if stored is None or stored.at is None or live.at is None or live.at >= stored.at:
        return live
    return stored


def _row(
    db: Session,
    contract: Instrument,
    right: Right,
    spot: Decimal,
    expiry: date,
    now: datetime,
    rules: QuoteRules,
    live_quote: Quote | None = None,
) -> LiveChainRow:
    strike = contract.strike
    if strike is None:
        raise ValueError(f"option contract {contract.symbol} has no strike")
    leg = _leg_quote(live_quote, _latest_quote(db, contract.id, now))
    quote_at = None if leg is None else leg.at
    fill_quote = None if leg is None else FillQuote(leg.bid, leg.ask, quote_at)
    _, reason = option_fill_price(fill_quote, "BUY", now, rules, contract.tick_size)
    usable = reason is None and leg is not None
    iv: Decimal | None = None
    solved: Greeks | None = None
    if usable and leg is not None and leg.bid is not None and leg.ask is not None:
        mid = (leg.bid + leg.ask) / TWO
        t = year_fraction(now, expiry)
        r, q = risk_free_rate(), dividend_yield(contract.underlying_symbol or "")
        iv = implied_vol(mid, spot, strike, t, r, q, right)
        if iv is not None:
            solved = greeks(spot, strike, t, r, q, iv, right, year_basis=rate("year_basis"))
    live_oi = None if live_quote is None else live_quote.open_interest
    age = None if quote_at is None else round((as_utc(now) - quote_at).total_seconds(), 3)
    return LiveChainRow(
        symbol=contract.symbol,
        right=right,
        strike=strike,
        premium=None if leg is None else leg.ltp,
        bid=None if leg is None else leg.bid,
        ask=None if leg is None else leg.ask,
        oi=live_oi if live_oi is not None else _latest_oi(db, contract.id, now),
        iv=iv,
        greeks=solved,
        quote_at=quote_at,
        usable=usable,
        oi_change=oi_change(live_quote) if live_oi is not None else None,
        quote_age_seconds=age,
        quote_source=None if leg is None else leg.source,
    )


def _fresh(quote: Quote | None, now: datetime, max_age: int) -> bool:
    if not _has_price(quote) or quote is None:
        return False
    return (as_utc(now) - as_utc(quote.received_at)).total_seconds() <= max_age


def build_live_chain(
    db: Session,
    underlying: str,
    expiry: date,
    now: datetime,
    rules: QuoteRules,
    strikes_each_side: int = 10,
    live: LiveQuotes | None = None,
) -> LiveChain | None:
    """The chain for one expiry, or None while no spot price can be had (no live index quote,
    no REST quote and no stored live bar)."""
    spot_source = "live"
    spot_row = _live_spot(db, underlying, now, live)
    if spot_row is None:
        spot_source = "stored"
        spot_row = _latest_spot(db, underlying, now)
    if spot_row is None:
        return None
    spot, spot_at = spot_row
    step = require_strike_step(db, underlying)
    atm = atm_strike(spot, step)
    low = atm - step * strikes_each_side
    high = atm + step * strikes_each_side
    contracts = db.scalars(
        select(Instrument)
        .where(
            Instrument.segment == "OPT",
            Instrument.underlying_symbol == underlying,
            Instrument.data_source == SCRIP_MASTER_SOURCE,
            Instrument.active.is_(True),
            Instrument.expiry_date == expiry,
            Instrument.option_type.in_(("CE", "PE")),
            Instrument.strike.is_not(None),
            Instrument.strike >= low,
            Instrument.strike <= high,
        )
        .order_by(Instrument.strike, Instrument.option_type)
    ).all()
    future = _nearest_future(db, underlying, expiry)
    futures_quote: Quote | None = None
    live_quotes: dict[str, Quote | None] = {}
    if live is not None:
        # Stream first, nearest the ATM first; what the cap refuses is REST-filled below.
        by_distance = sorted(contracts, key=lambda c: (abs((c.strike or atm) - atm), c.strike))
        index = _spot_instrument(db, underlying)
        wanted = [i for i in (index, future) if i is not None] + list(by_distance)
        live.hold(wanted)
        if future is not None:
            futures_quote = live.get(future)
            if futures_quote is None or futures_quote.ltp is None:
                futures_quote = live.pull_quote(future, now) or futures_quote
        for contract in by_distance:
            quote = live.get(contract)
            if not _fresh(quote, now, rules.option_max_age):
                snapshot = _latest_quote(db, contract.id, now)
                stored_at = None if snapshot is None else snapshot.quote_at_utc
                stored_fresh = stored_at is not None and (
                    (as_utc(now) - as_utc(stored_at)).total_seconds() <= rules.option_max_age
                )
                if not stored_fresh:
                    quote = live.pull_quote(contract, now) or quote
            live_quotes[contract.id] = quote
    rows: list[LiveChainRow] = []
    for contract in contracts:
        right: Right = "CE" if contract.option_type == "CE" else "PE"
        rows.append(
            _row(db, contract, right, spot, expiry, now, rules, live_quotes.get(contract.id))
        )
    call_oi = sum(
        ((row.oi or Decimal("0")) for row in rows if row.right == "CE"),
        Decimal("0"),
    )
    put_oi = sum(
        ((row.oi or Decimal("0")) for row in rows if row.right == "PE"),
        Decimal("0"),
    )
    put_call_ratio = put_oi / call_oi if call_oi > 0 else None
    strike_to_pain: dict[Decimal, Decimal] = {}
    strikes = sorted({row.strike for row in rows})
    for test in strikes:
        pain = Decimal("0")
        for row in rows:
            if row.oi is None:
                continue
            if row.right == "CE" and test > row.strike:
                pain += (test - row.strike) * row.oi
            elif row.right == "PE" and test < row.strike:
                pain += (row.strike - test) * row.oi
        strike_to_pain[test] = pain
    max_pain = min(strike_to_pain, key=strike_to_pain.__getitem__) if strike_to_pain else None
    return LiveChain(
        underlying,
        expiry,
        spot,
        spot_at,
        step,
        atm,
        rows,
        put_call_ratio=put_call_ratio,
        max_pain=max_pain,
        futures_price=None if futures_quote is None else futures_quote.ltp,
        spot_source=spot_source,
        futures_symbol=None if future is None else future.symbol,
        futures_expiry=None if future is None else future.expiry_date,
        subscribed=0 if live is None else live.held,
        refused=0 if live is None else len(live.refused),
        rest_calls=0 if live is None else live.rest_calls,
        rest_error=None if live is None else live.rest_error,
    )
