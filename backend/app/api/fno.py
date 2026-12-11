"""F&O read API (docs/19 1b-a, D119). The underlyings and their contracts come from the broker's
public contract files; the synthetic series exists for the offline sample names only. No scrape of
nseindia.com."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import get_current_user, require_owner
from app.core.config import get_settings
from app.core.errors import AppError, NotFoundError, ValidationError
from app.core.sessions import is_trading_day
from app.core.time import as_utc, now_utc, to_ist
from app.db.base import get_db
from app.db.models import Instrument, User
from app.fno import master_files
from app.fno.catalog import upsert_synthetic_contracts
from app.fno.rates import FNO_RATES, strike_step
from app.fno.series import load_continuous
from app.fno.synthetic import SOURCE, contracts_between, synthetic_window
from app.fno.underlyings import (
    get_underlying,
    is_sample,
    public_underlying,
    require_sample_for_synthetic,
    require_underlying,
    search_underlyings,
)
from app.live.quotes import rules_from_settings
from app.options.chain import build_chain, chain_meta
from app.options.live_chain import LiveQuotes, build_live_chain, live_expiries
from app.options.run import spot_on_or_before
from app.options.selection import atm_strike

router = APIRouter(prefix="/fno", tags=["fno"])

NO_PRICE_RETRY_SECONDS = 5


class NoPriceYet(AppError):
    """The live chain has no spot price yet: not subscribed long enough, REST not answering, or
    no session. Temporary, so the screen retries (I-2F item 1)."""

    code = "NO_PRICE_YET"
    http_status = 503


def _chain_live_quotes() -> LiveQuotes | None:
    """The live book, stream subscriptions and REST quote of the running stack, or None when no
    live stack can be built (the chain then reads stored data only)."""
    from app.live.quote_subscriptions import get_quote_subscription_manager
    from app.live.runtime import get_runtime, live_stack

    try:
        runtime = get_runtime()
        stack = live_stack()
    except AppError:
        return None
    manager = get_quote_subscription_manager(runtime.settings.live_max_subscriptions, runtime.feed)
    pull = stack.pull_quote if stack.sessions.current() is not None else None
    return LiveQuotes(
        quotes=runtime.quotes, exchange_of=stack.exchange_of, pull=pull, subscriptions=manager
    )


def _underlying_or_400(db: Session, symbol: str) -> str:
    return require_underlying(db, symbol).key


@router.get("/underlyings")
def list_underlyings(
    search: str | None = Query(default=None, max_length=50),
    kind: str | None = Query(default=None, pattern="^(index|stock)$"),
    exchange: str | None = Query(default=None, pattern="^(NSE|BSE)$"),
    active: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Every F&O underlying the contract files list, with today's lot size and strike step."""
    rows, total = search_underlyings(
        db, search=search, kind=kind, exchange=exchange, active=active, limit=limit, offset=offset
    )
    today = to_ist(now_utc()).date()
    return {
        "items": [public_underlying(db, row, today) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/underlyings/{key}")
def underlying_detail(
    key: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """One underlying: lot size today and per future expiry, the listed expiries, the strike step
    and its spot instrument. An inactive name is shown (it left the file), not hidden."""
    row = get_underlying(db, key[:50])
    if row is None:
        raise NotFoundError("unknown underlying", details={"underlying": key[:50]})
    return public_underlying(db, row, to_ist(now_utc()).date(), detail=True)


@router.get("/master")
def master_status(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """The contract files: last import of each (time, status, digest, reason) and what is stored."""
    return master_files.status(db)


@router.post("/master/refresh")
def master_refresh(
    _: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Download and import the files now. A failed file leaves the stored data as it was and says
    why. Public downloads only; no broker login."""
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False, future=True)
    return {"results": master_files.refresh_all(factory, trigger="manual")}


@router.get("/expiries")
def list_expiries(
    underlying: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = _underlying_or_400(db, underlying)
    row = require_underlying(db, name)
    if row.source == "scrip_master":
        return _listed_expiries(db, name)
    upsert_synthetic_contracts(db, to_ist(now_utc()).date())
    db.commit()
    start, end = synthetic_window(to_ist(now_utc()).date())
    specs = contracts_between(name, start, end, series="both")
    return {
        "underlying": name,
        "data_source": SOURCE,
        "rates_as_of": str(FNO_RATES["rates_as_of"]),
        "rates_status": str(FNO_RATES["status"]),
        "caveat": str(FNO_RATES["caveat"]),
        "expiries": [
            {
                "expiry": spec.expiry.isoformat(),
                "series": spec.series,
                "symbol": spec.symbol,
                "lot_size": spec.lot_size,
            }
            for spec in specs
        ],
    }


def _listed_expiries(db: Session, name: str) -> dict[str, Any]:
    """The futures the contract files list for an underlying: expiry, contract and lot size."""
    today = to_ist(now_utc()).date()
    futures = db.scalars(
        select(Instrument)
        .where(
            Instrument.underlying_symbol == name,
            Instrument.segment == "FUT",
            Instrument.data_source == "scrip_master",
            Instrument.active.is_(True),
            Instrument.expiry_date >= today,
        )
        .order_by(Instrument.expiry_date)
    ).all()
    return {
        "underlying": name,
        "data_source": "scrip_master",
        "rates_as_of": str(FNO_RATES["rates_as_of"]),
        "rates_status": str(FNO_RATES["status"]),
        "caveat": str(FNO_RATES["caveat"]),
        "expiries": [
            {
                "expiry": row.expiry_date.isoformat(),
                "series": "listed",
                "symbol": row.symbol,
                "lot_size": row.lot_size,
            }
            for row in futures
            if row.expiry_date is not None
        ],
    }


@router.get("/continuous")
def continuous(
    underlying: str,
    timeframe: str = "15m",
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = require_underlying(db, underlying)
    name = row.key
    sample = is_sample(db, name)
    instrument = db.scalar(select(Instrument).where(Instrument.symbol == name))
    if instrument is None:
        instrument = db.scalar(
            select(Instrument).where(
                Instrument.underlying_symbol == name, Instrument.segment == "IDX"
            )
        )
    if instrument is None and row.spot_instrument_id is not None:
        instrument = db.get(Instrument, row.spot_instrument_id)
    if instrument is None:
        if not sample:
            raise ValidationError(
                "no spot instrument for this underlying; refresh the contract files",
                details={"underlying": name},
            )
        instrument = Instrument(
            symbol=name, exchange="NSE", segment="IDX", name=name, data_source=SOURCE
        )
        db.add(instrument)
        db.flush()
    now = now_utc()
    end = as_utc(to_ts) if to_ts is not None else now
    try:
        loaded = load_continuous(db, instrument, timeframe, end, now)
    except ValueError as exc:
        raise ValidationError(str(exc), details={"underlying": name}) from exc
    start = as_utc(from_ts) if from_ts is not None else None
    bars = [b for b in loaded.bars if start is None or b.ts >= start]
    return {
        "underlying": name,
        "timeframe": timeframe,
        "data_source": SOURCE if sample else "scrip_master",
        "adjustment": "prefix_consistent",
        "rates_status": str(FNO_RATES["status"]),
        "caveat": str(FNO_RATES["caveat"]),
        "bars": [
            {
                "ts": b.ts.isoformat(),
                "open": str(b.open),
                "high": str(b.high),
                "low": str(b.low),
                "close": str(b.close),
            }
            for b in bars
        ],
    }


@router.get("/chain")
def option_chain(
    underlying: str,
    expiry: date,
    as_of: date,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Strike chain priced from the underlying close on `as_of`. Later bars are not used."""
    name = _underlying_or_400(db, underlying)
    require_sample_for_synthetic(db, name)
    if as_of > expiry:
        raise ValidationError(
            "as_of is after expiry",
            details={"as_of": as_of.isoformat(), "expiry": expiry.isoformat()},
        )
    if not is_trading_day(expiry):
        raise ValidationError("expiry is not a trading day", details={"expiry": expiry.isoformat()})
    spot = spot_on_or_before(name, as_of)
    if spot is None:
        raise ValidationError(
            "no underlying close on or before as_of", details={"as_of": as_of.isoformat()}
        )
    rows = build_chain(name, expiry, as_of, spot)
    return {
        "underlying": name,
        "expiry": expiry.isoformat(),
        "as_of": as_of.isoformat(),
        "spot": str(spot),
        "strike_step": str(strike_step(name)),
        "atm_strike": str(atm_strike(spot, strike_step(name))),
        "data_source": SOURCE,
        **chain_meta(),
        "rows": [{"bid": None, "ask": None, "oi": None, **row.to_json()} for row in rows],
    }


@router.get("/live-expiries")
def live_option_expiries(
    underlying: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Expiries of the real option contracts in the scrip master. Read only."""
    name = _underlying_or_400(db, underlying)
    days = live_expiries(db, name, to_ist(now_utc()).date())
    return {"underlying": name, "expiries": [day.isoformat() for day in days]}


@router.get("/chain/live")
def live_option_chain(
    underlying: str,
    expiry: date,
    strikes_each_side: int = Query(default=10, ge=1, le=40),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The chain from real quotes (live, REST-filled or stored). Nothing is estimated; a contract
    with no usable quote shows its bid, ask and last price and no IV or Greeks, and a contract
    with no quote shows nothing. No spot price yet: 503 NO_PRICE_YET, retry in a few seconds."""
    name = _underlying_or_400(db, underlying)
    now = now_utc()
    live = _chain_live_quotes()
    chain = build_live_chain(
        db,
        name,
        expiry,
        now,
        rules_from_settings(get_settings()),
        strikes_each_side=strikes_each_side,
        live=live,
    )
    if chain is None:
        reason = "no quote received yet"
        if live is not None and live.pull is None:
            reason = "not logged in to the broker"
        elif live is not None and live.rest_error:
            reason = live.rest_error
        raise NoPriceYet(
            f"No {name} price yet; retry in a few seconds.",
            details={
                "underlying": name,
                "retry_after_seconds": NO_PRICE_RETRY_SECONDS,
                "reason": reason,
            },
        )
    return {
        "underlying": name,
        "expiry": expiry.isoformat(),
        "as_of": chain.spot_at.isoformat(),
        "spot": str(chain.spot),
        "strike_step": str(chain.strike_step),
        "atm_strike": str(chain.atm),
        "data_source": "flattrade_live",
        "iv_source": "market",
        "rates_as_of": str(FNO_RATES["rates_as_of"]),
        "rates_status": str(FNO_RATES["status"]),
        "caveat": str(FNO_RATES["caveat"]),
        "put_call_ratio": None if chain.put_call_ratio is None else str(chain.put_call_ratio),
        "max_pain": None if chain.max_pain is None else str(chain.max_pain),
        "futures_price": None if chain.futures_price is None else str(chain.futures_price),
        "futures_symbol": chain.futures_symbol,
        "futures_expiry": None
        if chain.futures_expiry is None
        else chain.futures_expiry.isoformat(),
        "spot_source": chain.spot_source,
        "quotes_subscribed": chain.subscribed,
        "quotes_refused": chain.refused,
        "rest_quotes": chain.rest_calls,
        "rest_error": chain.rest_error,
        "rows": [row.to_json() for row in chain.rows],
    }
