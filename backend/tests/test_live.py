"""Live feed invariants: forming bar, closed-bar stability, higher-timeframe rebuild,
session/weekend gating."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import IST, as_utc, to_ist
from app.data.live import advance_live
from app.data.provision import ensure_market_data
from app.db.models import Candle, Instrument


def _ist(y: int, mo: int, d: int, h: int, mi: int, s: int = 0) -> datetime:
    return IST.localize(datetime(y, mo, d, h, mi, s))


def _rows(db: Session, instrument: Instrument, timeframe: str) -> list[Candle]:
    stmt = (
        select(Candle)
        .where(Candle.instrument_id == instrument.id, Candle.timeframe == timeframe)
        .order_by(Candle.ts_utc)
    )
    return list(db.scalars(stmt).all())


def _snapshot(db: Session, instrument: Instrument, timeframe: str = "1m") -> list[tuple]:
    return [
        (as_utc(c.ts_utc), c.open, c.high, c.low, c.close, c.volume)
        for c in _rows(db, instrument, timeframe)
    ]


NOW = _ist(2026, 11, 25, 10, 0)  # provisioned mid-session on Wednesday


def _provisioned(db: Session, instrument: Instrument) -> None:
    assert ensure_market_data(db, instrument, NOW) is True


def test_forming_minute_is_bounded_by_now(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    advance_live(db, instrument, _ist(2026, 11, 25, 10, 0, 30))

    today = [
        c for c in _rows(db, instrument, "1m") if to_ist(c.ts_utc).date() == date(2026, 11, 25)
    ]
    assert len(today) == 46  # 09:15 .. 10:00 inclusive
    assert to_ist(today[-1].ts_utc) == _ist(2026, 11, 25, 10, 0)
    assert all(to_ist(c.ts_utc) <= _ist(2026, 11, 25, 10, 0) for c in today)


def test_same_now_is_idempotent(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    now = _ist(2026, 11, 25, 10, 0, 30)
    advance_live(db, instrument, now)
    before = _snapshot(db, instrument)
    advance_live(db, instrument, now)
    assert _snapshot(db, instrument) == before


def test_closed_minutes_are_stable(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    advance_live(db, instrument, _ist(2026, 11, 25, 10, 5, 0))
    closed_before = [
        r for r in _snapshot(db, instrument) if r[0] <= as_utc(_ist(2026, 11, 25, 10, 4))
    ]

    advance_live(db, instrument, _ist(2026, 11, 25, 10, 6, 30))
    closed_after = [
        r for r in _snapshot(db, instrument) if r[0] <= as_utc(_ist(2026, 11, 25, 10, 4))
    ]
    assert closed_after == closed_before


def test_higher_timeframe_rebuilt_from_minutes(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    advance_live(db, instrument, _ist(2026, 11, 25, 10, 0, 30))

    minutes = [
        c for c in _rows(db, instrument, "1m") if to_ist(c.ts_utc).date() == date(2026, 11, 25)
    ]
    daily = [
        c for c in _rows(db, instrument, "1d") if to_ist(c.ts_utc).date() == date(2026, 11, 25)
    ]
    assert len(daily) == 1
    assert daily[0].volume == sum((m.volume for m in minutes), Decimal(0))
    assert daily[0].high == max(m.high for m in minutes)
    assert daily[0].low == min(m.low for m in minutes)

    first_5m = [
        c for c in _rows(db, instrument, "5m") if to_ist(c.ts_utc) == _ist(2026, 11, 25, 9, 15)
    ]
    first_five_minutes = [m for m in minutes if to_ist(m.ts_utc) < _ist(2026, 11, 25, 9, 20)]
    assert len(first_5m) == 1
    assert first_5m[0].volume == sum((m.volume for m in first_five_minutes), Decimal(0))


def test_catch_up_after_close_writes_full_session_and_stops(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    written = advance_live(db, instrument, _ist(2026, 11, 25, 16, 0))
    assert written == 375

    today = [
        c for c in _rows(db, instrument, "1m") if to_ist(c.ts_utc).date() == date(2026, 11, 25)
    ]
    assert len(today) == 375
    assert to_ist(today[-1].ts_utc) == _ist(2026, 11, 25, 15, 29)

    daily = [
        c for c in _rows(db, instrument, "1d") if to_ist(c.ts_utc).date() == date(2026, 11, 25)
    ]
    assert len(daily) == 1
    assert daily[0].volume == sum((m.volume for m in today), Decimal(0))


def test_no_bars_on_weekend(db: Session, instrument: Instrument):
    _provisioned(db, instrument)
    saturday = _ist(2026, 11, 28, 12, 0)
    for _ in range(10):  # catch-up is capped per call
        if advance_live(db, instrument, saturday) == 0:
            break
    weekend = [c for c in _rows(db, instrument, "1m") if to_ist(c.ts_utc).weekday() >= 5]
    assert weekend == []
    last = to_ist(_rows(db, instrument, "1m")[-1].ts_utc)
    assert last.date() == date(2026, 11, 27)
    assert last.time() == _ist(2026, 11, 27, 15, 29).time()
