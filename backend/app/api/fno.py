"""F&O read API (docs/19 1b-a). Synthetic until a bhavcopy file is supplied.
No scrape of nseindia.com."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.errors import ValidationError
from app.core.sessions import is_trading_day
from app.core.time import as_utc, now_utc, to_ist
from app.db.base import get_db
from app.db.models import Instrument, User
from app.fno.catalog import upsert_synthetic_contracts
from app.fno.rates import FNO_RATES, strike_step
from app.fno.series import load_continuous
from app.fno.synthetic import SOURCE, contracts_between, synthetic_window
from app.fno.underlyings import resolve_underlying
from app.live.quotes import rules_from_settings
from app.options.chain import build_chain, chain_meta
from app.options.live_chain import build_live_chain, live_expiries
from app.options.run import spot_on_or_before
from app.options.selection import atm_strike

router = APIRouter(prefix="/fno", tags=["fno"])


def _underlying_or_400(symbol: str) -> str:
    resolved = resolve_underlying(symbol)
    if resolved is None:
        raise ValidationError("unknown underlying", details={"underlying": symbol})
    return resolved


@router.get("/expiries")
def list_expiries(
    underlying: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = _underlying_or_400(underlying)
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


@router.get("/continuous")
def continuous(
    underlying: str,
    timeframe: str = "15m",
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    name = _underlying_or_400(underlying)
    instrument = db.scalar(select(Instrument).where(Instrument.symbol == name))
    if instrument is None:
        instrument = db.scalar(
            select(Instrument).where(
                Instrument.underlying_symbol == name, Instrument.segment == "IDX"
            )
        )
    if instrument is None:
        instrument = Instrument(
            symbol=name, exchange="NSE", segment="IDX", name=name, data_source=SOURCE
        )
        db.add(instrument)
        db.flush()
    now = now_utc()
    end = as_utc(to_ts) if to_ts is not None else now
    loaded = load_continuous(db, instrument, timeframe, end, now)
    start = as_utc(from_ts) if from_ts is not None else None
    bars = [b for b in loaded.bars if start is None or b.ts >= start]
    return {
        "underlying": name,
        "timeframe": timeframe,
        "data_source": SOURCE,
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
) -> dict[str, Any]:
    """Strike chain priced from the underlying close on `as_of`. Later bars are not used."""
    name = _underlying_or_400(underlying)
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
        "rows": [
            {"bid": None, "ask": None, "oi": None, **row.to_json()} for row in rows
        ],
    }


@router.get("/live-expiries")
def live_option_expiries(
    underlying: str,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Expiries of the real option contracts in the scrip master. Read only."""
    name = _underlying_or_400(underlying)
    days = live_expiries(db, name, to_ist(now_utc()).date())
    return {"underlying": name, "expiries": [day.isoformat() for day in days]}


@router.get("/chain/live")
def live_option_chain(
    underlying: str,
    expiry: date,
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The chain from stored real quotes. Nothing is estimated; a contract with no usable quote
    shows its stored bid, ask and last price and no IV or Greeks."""
    name = _underlying_or_400(underlying)
    now = now_utc()
    chain = build_live_chain(db, name, expiry, now, rules_from_settings(get_settings()))
    if chain is None:
        raise ValidationError(
            "no live index data yet for this underlying", details={"underlying": name}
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
        "rows": [row.to_json() for row in chain.rows],
    }
