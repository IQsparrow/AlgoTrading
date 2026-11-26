"""Minute bars from ticks, quote snapshots, and the real-data write path (D82, D63)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.time import IST
from app.data.provision import ensure_market_data
from app.db.models import Candle, Instrument, LiveQuoteSnapshot
from app.fno.real_contracts import REAL_LIVE_SOURCE
from app.live.bars import ClosedMinute, MinuteBuilder
from app.live.store import write_live_minutes


def _ist(hour: int, minute: int, second: int = 0) -> datetime:
    return IST.localize(datetime(2026, 11, 26, hour, minute, second)).astimezone(UTC)


def _fut(db: Session, source: str = "scrip_master") -> Instrument:
    row = Instrument(
        symbol="NIFTY-FUT-2026-12-31",
        exchange="NSE",
        segment="FUT",
        name="NIFTY FUT",
        underlying_symbol="NIFTY",
        expiry_date=date(2026, 12, 31),
        lot_size=50,
        tick_size=Decimal("0.05"),
        instrument_token="35001",
        data_source=source,
        active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_a_minute_is_final_only_after_it_ends_and_carries_ohlc_and_volume():
    builder = MinuteBuilder()
    builder.on_trade(_ist(9, 15, 5), Decimal("100"), Decimal("1000"))
    builder.on_trade(_ist(9, 15, 20), Decimal("103"), Decimal("1010"))
    builder.on_trade(_ist(9, 15, 50), Decimal("99"), Decimal("1015"))
    assert builder.close_due(_ist(9, 15, 59)) == []  # still forming
    closed = builder.close_due(_ist(9, 16, 0))
    assert len(closed) == 1
    bar = closed[0]
    assert (bar.open, bar.high, bar.low, bar.close) == (
        Decimal("100"),
        Decimal("103"),
        Decimal("99"),
        Decimal("99"),
    )
    assert bar.volume == Decimal("15")
    assert bar.carried is False


def test_a_quiet_minute_is_carried_only_when_the_feed_was_alive_during_it():
    builder = MinuteBuilder()
    builder.on_trade(_ist(9, 15, 5), Decimal("100"), None)
    builder.feed_alive(_ist(9, 16, 30))  # a heartbeat inside 09:16
    closed = builder.close_due(_ist(9, 17, 0))
    carried = [m for m in closed if m.carried]
    assert [m.ts_utc for m in carried] == [_ist(9, 16)]
    assert carried[0].close == Decimal("100")
    assert carried[0].volume == Decimal("0")


def test_a_minute_without_any_feed_message_is_a_gap_not_a_flat_bar():
    builder = MinuteBuilder()
    builder.on_trade(_ist(9, 15, 5), Decimal("100"), None)
    builder.feed_alive(_ist(9, 16, 30))
    closed = builder.close_due(_ist(9, 19, 0))
    starts = [m.ts_utc for m in closed]
    assert _ist(9, 17) not in starts and _ist(9, 18) not in starts


def test_quote_snapshot_is_the_latest_quote_before_the_minute_ended():
    builder = MinuteBuilder()
    builder.on_quote(_ist(9, 15, 10), Decimal("99"), Decimal("100"))
    builder.on_trade(_ist(9, 15, 5), Decimal("100"), None)
    late = _ist(9, 16, 0) + timedelta(microseconds=500000)
    builder.on_quote(late, Decimal("50"), Decimal("200"))  # after the end
    bar = builder.close_due(_ist(9, 16, 1))[0]
    assert (bar.bid, bar.ask, bar.quote_at) == (Decimal("99"), Decimal("100"), _ist(9, 15, 10))


def test_session_outside_minutes_are_ignored():
    builder = MinuteBuilder()
    assert builder.on_trade(_ist(9, 0), Decimal("100"), None) == []
    assert builder.on_trade(_ist(15, 30, 10), Decimal("100"), None) == []
    assert builder.close_due(_ist(16, 0)) == []


def test_real_minutes_are_written_with_snapshots_gap_flags_and_completed_higher_bars(db: Session):
    fut = _fut(db)

    def minute(hour_min: int, price: str, bid: str | None = None) -> ClosedMinute:
        ts = _ist(9, hour_min)
        return ClosedMinute(
            ts_utc=ts,
            open=Decimal(price),
            high=Decimal(price),
            low=Decimal(price),
            close=Decimal(price),
            volume=Decimal("1"),
            carried=False,
            bid=None if bid is None else Decimal(bid),
            ask=None if bid is None else Decimal(bid) + Decimal("0.1"),
            quote_at=ts,
        )

    minutes = [minute(m, "100", "99.9") for m in range(15, 20)] + [minute(21, "101")]
    assert write_live_minutes(db, fut, minutes) == 6
    rows = db.scalars(
        select(Candle).where(Candle.instrument_id == fut.id, Candle.timeframe == "1m")
    ).all()
    assert len(rows) == 6
    gap_bar = next(r for r in rows if r.ts_utc.replace(tzinfo=UTC) == _ist(9, 21))
    assert "GAP" in gap_bar.quality_flags
    five = db.scalars(
        select(Candle).where(Candle.instrument_id == fut.id, Candle.timeframe == "5m")
    ).all()
    assert [r.ts_utc.replace(tzinfo=UTC) for r in five] == [_ist(9, 15)]  # 09:20 bucket is open
    assert db.scalar(
        select(LiveQuoteSnapshot.id).where(
            LiveQuoteSnapshot.ts_utc == _ist(9, 15).replace(tzinfo=None)
        )
    )


def test_synthetic_or_unknown_sources_never_receive_live_bars(db: Session):
    minute = ClosedMinute(
        ts_utc=_ist(9, 15),
        open=Decimal("1"),
        high=Decimal("1"),
        low=Decimal("1"),
        close=Decimal("1"),
        volume=Decimal("0"),
        carried=False,
        bid=None,
        ask=None,
        quote_at=None,
    )
    for source in ("synthetic", ""):
        instrument = _fut(db, source=source)
        with pytest.raises(ValueError):
            write_live_minutes(db, instrument, [minute])
        db.delete(instrument)
        db.commit()


def test_the_live_index_is_never_provisioned_with_synthetic_history(db: Session):
    index = Instrument(
        symbol="NIFTY-LIVE",
        exchange="NSE",
        segment="IDX",
        name="live",
        underlying_symbol="NIFTY",
        instrument_token="26000",
        data_source=REAL_LIVE_SOURCE,
        active=True,
    )
    db.add(index)
    db.commit()
    assert ensure_market_data(db, index, datetime(2026, 11, 26, 4, 0, tzinfo=UTC)) is False
    assert db.scalar(select(Candle.id).where(Candle.instrument_id == index.id)) is None


def test_stored_minute_timestamps_are_utc_aware_after_a_round_trip(db: Session):
    fut = _fut(db)
    minute = ClosedMinute(
        ts_utc=_ist(10, 0),
        open=Decimal("1"),
        high=Decimal("1"),
        low=Decimal("1"),
        close=Decimal("1"),
        volume=Decimal("0"),
        carried=False,
        bid=None,
        ask=None,
        quote_at=None,
    )
    write_live_minutes(db, fut, [minute])
    row = db.scalar(select(Candle).where(Candle.instrument_id == fut.id))
    assert row is not None
    assert row.ts_utc.replace(tzinfo=UTC) == _ist(10, 0)
    assert timedelta(0) == row.ts_utc.replace(tzinfo=UTC) - _ist(10, 0)
