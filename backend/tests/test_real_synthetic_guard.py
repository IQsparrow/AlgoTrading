"""One source per series (D63): real F&O contracts never receive synthetic bars, and a series
never mixes real and synthetic contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.adapters.csv_adapter import CSVAdapter
from app.data.provision import WINDOW_END, WINDOW_START, ensure_market_data
from app.data.service import run_ingestion
from app.data.synthetic import SyntheticAdapter
from app.db.models import Candle, Instrument
from app.fno.series import load_continuous

NOW = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)
TO_TS = datetime(2026, 11, 26, 4, 0, tzinfo=UTC)


def _future(symbol: str, source: str, expiry_day: int, lot: int = 50) -> Instrument:
    return Instrument(
        symbol=symbol,
        exchange="NSE",
        segment="FUT",
        name=symbol,
        lot_size=lot,
        tick_size=Decimal("0.05"),
        underlying_symbol="NIFTY",
        expiry_date=datetime(2026, 11, expiry_day).date(),
        data_source=source,
        active=True,
    )


def _daily(db: Session, instrument: Instrument, closes: list[Decimal]) -> None:
    for offset, close in enumerate(closes):
        db.add(
            Candle(
                instrument_id=instrument.id,
                timeframe="1d",
                ts_utc=datetime(2026, 11, 18 + offset, 18, 30, tzinfo=UTC),
                open=close,
                high=close,
                low=close,
                close=close,
                volume=Decimal("1000"),
                quality_flags="",
            )
        )


def test_a_real_contract_never_gets_synthetic_history(db: Session):
    real = _future("NIFTY-FUT-2026-11-19", "nse_bhavcopy", 19)
    db.add(real)
    db.commit()

    assert ensure_market_data(db, real, NOW) is False
    assert db.scalars(select(Candle).where(Candle.instrument_id == real.id)).all() == []


def test_ingestion_refuses_synthetic_bars_for_a_real_contract(db: Session):
    real = _future("NIFTY-FUT-2026-11-19", "nse_bhavcopy", 19)
    db.add(real)
    db.commit()

    job = run_ingestion(db, SyntheticAdapter(NOW), real, "1d", WINDOW_START, WINDOW_END)

    assert job.status == "FAILED" and "real" in job.error
    assert db.scalars(select(Candle).where(Candle.instrument_id == real.id)).all() == []


def test_ingestion_refuses_real_bars_for_a_synthetic_contract(db: Session, tmp_path: Path):
    synthetic = _future("NIFTY-FUT-M-2026-11-30", "synthetic", 30)
    db.add(synthetic)
    db.commit()

    job = run_ingestion(db, CSVAdapter(tmp_path), synthetic, "1d", WINDOW_START, WINDOW_END)

    assert job.status == "FAILED" and "synthetic" in job.error


def test_continuous_series_uses_real_contracts_only(db: Session):
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50")
    real = _future("NIFTY-FUT-2026-11-19", "nse_bhavcopy", 19)
    db.add_all([index, real])
    db.commit()
    _daily(db, real, [Decimal("23100.00"), Decimal("23180.00")])
    db.commit()

    loaded = load_continuous(db, index, "1d", TO_TS, NOW)

    assert loaded.rows and {r.instrument_id for r in loaded.rows} == {real.id}
    synthetic_candles = db.scalars(
        select(Candle).join(Instrument).where(Instrument.data_source == "synthetic")
    ).all()
    assert synthetic_candles == []


def test_real_series_without_bars_at_the_timeframe_is_refused_not_filled(db: Session):
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50")
    real = _future("NIFTY-FUT-2026-11-19", "nse_bhavcopy", 19)
    db.add_all([index, real])
    db.commit()
    _daily(db, real, [Decimal("23100.00")])
    db.commit()

    with pytest.raises(ValueError, match="no real bars at 15m"):
        load_continuous(db, index, "15m", TO_TS, NOW)


def test_continuous_bars_are_read_in_expiry_order_so_a_rerun_has_the_same_fingerprint(db: Session):
    index = Instrument(symbol="NIFTY 50", exchange="NSE", segment="IDX", name="Nifty 50")
    later = _future("NIFTY-FUT-2026-11-26", "nse_bhavcopy", 26)
    earlier = _future("NIFTY-FUT-2026-11-19", "nse_bhavcopy", 19)
    db.add(index)
    db.add(later)  # stored first, expires last
    db.commit()
    db.add(earlier)
    db.commit()
    _daily(db, later, [Decimal("23200.00")])
    _daily(db, earlier, [Decimal("23100.00")])
    db.commit()

    loaded = load_continuous(db, index, "1d", TO_TS, NOW)

    assert [r.instrument_id for r in loaded.rows] == [earlier.id, later.id]
