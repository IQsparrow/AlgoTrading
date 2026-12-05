"""Option chain from stored real data (D61, D82, D83). Nothing is estimated.

Spot is the latest stored bar of the live index. Premium, bid and ask are the latest stored quote
snapshot of each real contract. IV is solved from the mid of a usable quote (fresh, two-sided,
spread inside the fill limit) and is left empty otherwise, with no model fallback. Delta and the
other Greeks follow from that IV, so they are empty too when there is no usable quote.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import as_utc
from app.db.models import Candle, Instrument, LiveQuoteSnapshot
from app.fno.rates import dividend_yield, rate, risk_free_rate
from app.fno.real_contracts import REAL_LIVE_SOURCE, SCRIP_MASTER_SOURCE
from app.fno.underlyings import require_strike_step
from app.live.fills import FillQuote, option_fill_price
from app.live.master import nse_venue
from app.live.quotes import QuoteRules
from app.options.pricer import year_fraction
from app.options.pricing import Greeks, Right, greeks, implied_vol
from app.options.selection import atm_strike, format_strike

TWO = Decimal(2)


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

    def to_json(self) -> dict[str, str | bool | None]:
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
            "iv": text(self.iv),
            "delta": text(None if g is None else g.delta),
            "gamma": text(None if g is None else g.gamma),
            "theta": text(None if g is None else g.theta),
            "vega": text(None if g is None else g.vega),
            "quote_at": None if self.quote_at is None else self.quote_at.isoformat(),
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


def _row(
    db: Session,
    contract: Instrument,
    right: Right,
    spot: Decimal,
    expiry: date,
    now: datetime,
    rules: QuoteRules,
) -> LiveChainRow:
    strike = contract.strike
    if strike is None:
        raise ValueError(f"option contract {contract.symbol} has no strike")
    snapshot = _latest_quote(db, contract.id, now)
    quote_at = None if snapshot is None else snapshot.quote_at_utc
    fill_quote = (
        None if snapshot is None else FillQuote(snapshot.bid, snapshot.ask, snapshot.quote_at_utc)
    )
    _, reason = option_fill_price(fill_quote, "BUY", now, rules, contract.tick_size)
    usable = reason is None and snapshot is not None
    iv: Decimal | None = None
    solved: Greeks | None = None
    if usable and snapshot is not None and snapshot.bid is not None and snapshot.ask is not None:
        mid = (snapshot.bid + snapshot.ask) / TWO
        t = year_fraction(now, expiry)
        r, q = risk_free_rate(), dividend_yield(contract.underlying_symbol or "")
        iv = implied_vol(mid, spot, strike, t, r, q, right)
        if iv is not None:
            solved = greeks(spot, strike, t, r, q, iv, right, year_basis=rate("year_basis"))
    return LiveChainRow(
        symbol=contract.symbol,
        right=right,
        strike=strike,
        premium=None if snapshot is None else snapshot.ltp,
        bid=None if snapshot is None else snapshot.bid,
        ask=None if snapshot is None else snapshot.ask,
        oi=_latest_oi(db, contract.id, now),
        iv=iv,
        greeks=solved,
        quote_at=None if quote_at is None else as_utc(quote_at),
        usable=usable,
    )


def build_live_chain(
    db: Session,
    underlying: str,
    expiry: date,
    now: datetime,
    rules: QuoteRules,
    strikes_each_side: int = 10,
) -> LiveChain | None:
    """The chain for one expiry from stored real data, or None while there is no live spot."""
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
        )
        .order_by(Instrument.strike, Instrument.option_type)
    ).all()
    rows: list[LiveChainRow] = []
    for contract in contracts:
        if contract.strike is None or contract.strike < low or contract.strike > high:
            continue
        right: Right = "CE" if contract.option_type == "CE" else "PE"
        rows.append(_row(db, contract, right, spot, expiry, now, rules))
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
    future = db.scalar(
        select(Instrument)
        .where(
            Instrument.underlying_symbol == underlying,
            Instrument.segment == "FUT",
            Instrument.data_source == SCRIP_MASTER_SOURCE,
            Instrument.active.is_(True),
            Instrument.expiry_date == expiry,
        )
        .limit(1)
    )
    futures_price = None
    if future is not None:
        from app.live.runtime import get_runtime

        exchange = nse_venue(future)
        quote = get_runtime().quotes.get(exchange, future.instrument_token or "")
        futures_price = None if quote is None else quote.ltp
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
        futures_price=futures_price,
    )
