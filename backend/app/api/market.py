"""Market session status and the holiday calendar (D102).

The calendar is entered by the owner from the exchange's published list. Until it is, every
weekday counts as a trading day and `holidays_loaded` is false, so the screen can say so.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.core import sessions
from app.core.errors import ValidationError
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import (
    PAPER_LIVE_MODE,
    Account,
    Instrument,
    MarketHoliday,
    PaperDeployment,
    User,
)
from app.market import snapshots

router = APIRouter(tags=["market"])
MAX_HOLIDAYS = 400


class Holiday(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    name: str = Field(default="", max_length=80)


class HolidayList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    holidays: list[Holiday] = Field(max_length=MAX_HOLIDAYS)


def load_holidays_from_db(db: Session) -> int:
    """Put the stored calendar in force for this process. Called at startup and after a change."""
    rows = db.scalars(select(MarketHoliday)).all()
    sessions.load_holidays({row.day: row.name for row in rows})
    return len(rows)


def _listing(db: Session) -> dict[str, Any]:
    rows = db.scalars(select(MarketHoliday).order_by(MarketHoliday.day)).all()
    return {
        "holidays": [{"day": r.day.isoformat(), "name": r.name} for r in rows],
        "holidays_loaded": bool(rows),
    }


@router.get("/market/status")
def market_status(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Session state for the top bar, and whether this user has live paper running."""
    live = db.scalar(
        select(PaperDeployment.id)
        .join(Account, Account.id == PaperDeployment.account_id)
        .where(
            Account.user_id == user.id,
            PaperDeployment.mode == PAPER_LIVE_MODE,
            PaperDeployment.enabled.is_(True),
        )
        .limit(1)
    )
    return {**sessions.market_status(now_utc()), "live_paper_active": live is not None}


@router.get("/market/holidays")
def list_holidays(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    del user
    return _listing(db)


@router.put("/market/holidays")
def replace_holidays(
    body: HolidayList, owner: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Replace the whole calendar. Weekend dates are refused: they are never trading days."""
    del owner
    days = [h.day for h in body.holidays]
    if len(set(days)) != len(days):
        raise ValidationError("a date appears more than once")
    weekend = [d.isoformat() for d in days if d.weekday() >= 5]
    if weekend:
        raise ValidationError(
            "weekend dates are not needed: " + ", ".join(weekend[:5]), {"dates": weekend}
        )
    for row in db.scalars(select(MarketHoliday)).all():
        db.delete(row)
    db.flush()
    for holiday in body.holidays:
        db.add(MarketHoliday(day=holiday.day, name=holiday.name.strip()))
    db.commit()
    load_holidays_from_db(db)
    return _listing(db)


# --- C-3: NSE bhavcopy snapshots, heatmap and movers (D132, docs/16 section 8)


@router.post("/market/snapshots")
def import_market_snapshot(
    file: UploadFile = File(...),
    _: User = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Import one NSE CM UDiFF bhavcopy (.zip or .csv). Importing a date again replaces it."""
    data = file.file.read(snapshots.MAX_FILE_BYTES + 1)
    text = snapshots.read_upload(data, file.filename or "upload")
    parsed = snapshots.parse_cm_bhavcopy(text, file.filename or "upload")
    return snapshots.import_snapshot(db, parsed, now_utc())


@router.get("/market/snapshots")
def list_market_snapshots(
    _: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return {"dates": snapshots.list_snapshot_dates(db)}


def feed_live_price(now: datetime) -> snapshots.LivePrice | None:
    """Fresh streamed quotes with the feed's previous close, in market hours only. The heatmap
    reads what the feed already has and opens no subscription of its own."""
    if not sessions.is_market_open(now):
        return None
    from app.live.runtime import get_runtime

    runtime = get_runtime()
    stack = runtime.stack
    if stack is None:
        return None
    stale_after = runtime.settings.feed_stale_seconds

    def price(inst: Instrument) -> tuple[Decimal, Decimal] | None:
        if not inst.instrument_token:
            return None
        exchange = stack.exchange_of(inst)
        quote = runtime.quotes.get(exchange, inst.instrument_token)
        age = runtime.quotes.age_seconds(exchange, inst.instrument_token, now)
        if quote is None or age is None or age > stale_after:
            return None
        if quote.ltp is None or quote.prev_close is None or quote.prev_close <= 0:
            return None
        return quote.ltp, quote.prev_close

    return price


@router.get("/market/heatmap")
def market_heatmap(
    universe: str = Query("fno"),
    symbols: str = Query("", max_length=8000),
    day: date | None = Query(None, alias="date"),
    limit: int = Query(snapshots.MAX_TILES, ge=1, le=snapshots.MAX_TILES),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return snapshots.heatmap(
        db,
        universe=universe,
        symbols=[s for s in symbols.split(",") if s.strip()],
        trade_date=day,
        live_price=feed_live_price(now_utc()),
        limit=limit,
    )
