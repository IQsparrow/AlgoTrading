"""scripts/regen_synthetic: only synthetic-only instruments are selected, a tampered bar is
detected and repaired, and a second regeneration is a no-op (deterministic generator)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.provision import provision_synthetic
from app.db.models import Candle, IngestionJob, Instrument
from scripts.regen_synthetic import diff_instrument, regenerate, synthetic_instruments

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def _index(db: Session, symbol: str = "NIFTY") -> Instrument:
    inst = Instrument(symbol=symbol, exchange="NSE", segment="IDX", name=symbol)
    db.add(inst)
    db.commit()
    return inst


def _all_clean(diffs) -> bool:
    return not any(d.dirty for d in diffs)


def test_only_synthetic_only_instruments_are_selected(db: Session):
    synthetic = _index(db, "NIFTY")
    csv_only = _index(db, "RELIANCE")
    mixed = _index(db, "BANKNIFTY")
    db.add_all(
        [
            IngestionJob(
                source="synthetic", instrument_id=synthetic.id, timeframe="1d",
                from_ts=NOW, to_ts=NOW, status="SUCCEEDED", rows_ingested=0,
            ),
            IngestionJob(
                source="csv", instrument_id=csv_only.id, timeframe="1d",
                from_ts=NOW, to_ts=NOW, status="SUCCEEDED", rows_ingested=0,
            ),
            IngestionJob(
                source="synthetic", instrument_id=mixed.id, timeframe="1d",
                from_ts=NOW, to_ts=NOW, status="SUCCEEDED", rows_ingested=0,
            ),
            IngestionJob(
                source="csv", instrument_id=mixed.id, timeframe="1d",
                from_ts=NOW, to_ts=NOW, status="SUCCEEDED", rows_ingested=0,
            ),
        ]
    )
    db.commit()

    assert [i.symbol for i in synthetic_instruments(db)] == ["NIFTY"]


def test_fresh_provisioning_is_clean_then_a_tampered_bar_is_repaired(db: Session):
    inst = _index(db)
    provision_synthetic(db, inst, NOW)
    db.commit()
    assert _all_clean(diff_instrument(db, inst, NOW))

    bar = db.scalars(
        select(Candle).where(Candle.instrument_id == inst.id, Candle.timeframe == "1d")
    ).first()
    bar.close = bar.close + Decimal("1")  # simulate a stale level from an older generator
    db.commit()

    dirty = {d.timeframe: d for d in diff_instrument(db, inst, NOW) if d.dirty}
    assert set(dirty) == {"1d"}
    assert dirty["1d"].changed == 1
    assert dirty["1d"].added == 0 and dirty["1d"].removed == 0

    regenerate(db, inst, NOW)
    assert _all_clean(diff_instrument(db, inst, NOW))


def test_a_second_regeneration_changes_nothing(db: Session):
    inst = _index(db)
    provision_synthetic(db, inst, NOW)
    db.commit()
    regenerate(db, inst, NOW)
    first = sorted(
        (c.timeframe, c.ts_utc, c.close)
        for c in db.scalars(select(Candle).where(Candle.instrument_id == inst.id))
    )

    regenerate(db, inst, NOW)
    second = sorted(
        (c.timeframe, c.ts_utc, c.close)
        for c in db.scalars(select(Candle).where(Candle.instrument_id == inst.id))
    )
    assert first == second
    assert _all_clean(diff_instrument(db, inst, NOW))
