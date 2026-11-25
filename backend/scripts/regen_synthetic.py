"""Regenerate synthetic candles after a generator or SEED_LEVELS change (D60 step 3).

Only instruments whose ingestion history is entirely synthetic are touched. An instrument with any
non-synthetic job (for example CSV) is skipped, and so is an instrument with no ingestion history.

Dry run by default: prints, per instrument and timeframe, how many stored bars would be unchanged,
changed, added, or removed. Pass --apply to delete the instrument's candles and re-provision them.
Re-running --apply after a successful run changes nothing (the generator is deterministic).

Run: python -m scripts.regen_synthetic            (dry run)
     python -m scripts.regen_synthetic --apply    (write)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.time import as_utc, now_utc
from app.data.provision import WINDOW_END, WINDOW_START, provision_synthetic, synthetic_adapter
from app.data.quality import validate_bars
from app.data.synthetic import SOURCE_NAME
from app.data.timeframes import INTERVAL_SECONDS
from app.db.base import SessionLocal
from app.db.models import Candle, IngestionJob, Instrument


@dataclass(frozen=True)
class TimeframeDiff:
    timeframe: str
    unchanged: int
    changed: int
    added: int
    removed: int

    @property
    def dirty(self) -> bool:
        return bool(self.changed or self.added or self.removed)


def synthetic_instruments(db: Session) -> list[Instrument]:
    """Instruments with synthetic ingestion history and no other source."""
    synthetic_ids = select(IngestionJob.instrument_id).where(IngestionJob.source == SOURCE_NAME)
    other_ids = select(IngestionJob.instrument_id).where(IngestionJob.source != SOURCE_NAME)
    return list(
        db.scalars(
            select(Instrument)
            .where(Instrument.id.in_(synthetic_ids), Instrument.id.not_in(other_ids))
            .order_by(Instrument.symbol)
        ).all()
    )


def _key(open_, high, low, close, volume) -> tuple:
    return (open_, high, low, close, volume)


def diff_instrument(db: Session, instrument: Instrument, now: datetime) -> list[TimeframeDiff]:
    """Compare stored candles with what the current generator would store. Writes nothing."""
    adapter = synthetic_adapter(instrument, now)
    start, end = as_utc(WINDOW_START), as_utc(WINDOW_END)
    diffs: list[TimeframeDiff] = []
    for timeframe in INTERVAL_SECONDS:
        bars = adapter.fetch(
            symbol=instrument.symbol, exchange=instrument.exchange, timeframe=timeframe
        ).bars
        fresh, _ = validate_bars([b for b in bars if start <= b.ts_utc <= end], timeframe)
        generated = {
            as_utc(b.ts_utc): _key(b.open, b.high, b.low, b.close, b.volume) for b in fresh
        }

        stored = {
            as_utc(c.ts_utc): _key(c.open, c.high, c.low, c.close, c.volume)
            for c in db.scalars(
                select(Candle).where(
                    Candle.instrument_id == instrument.id, Candle.timeframe == timeframe
                )
            )
        }
        common = generated.keys() & stored.keys()
        unchanged = sum(1 for ts in common if generated[ts] == stored[ts])
        diffs.append(
            TimeframeDiff(
                timeframe=timeframe,
                unchanged=unchanged,
                changed=len(common) - unchanged,
                added=len(generated.keys() - stored.keys()),
                removed=len(stored.keys() - generated.keys()),
            )
        )
    return diffs


def regenerate(db: Session, instrument: Instrument, now: datetime) -> None:
    """Delete the instrument's candles and provision them again from the current generator."""
    db.execute(delete(Candle).where(Candle.instrument_id == instrument.id))
    db.commit()
    provision_synthetic(db, instrument, now)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    args = parser.parse_args(argv)

    now = now_utc()
    db = SessionLocal()
    try:
        instruments = synthetic_instruments(db)
        if not instruments:
            print("no synthetic instruments found")
            return 0

        mode = "APPLY" if args.apply else "DRY RUN"
        print(f"{mode}: {len(instruments)} synthetic instrument(s)")
        dirty_instruments = 0
        for instrument in instruments:
            diffs = diff_instrument(db, instrument, now)
            dirty = [d for d in diffs if d.dirty]
            print(f"- {instrument.symbol} ({instrument.segment}): ", end="")
            if not dirty:
                print("up to date")
                continue
            dirty_instruments += 1
            print()
            for d in dirty:
                print(
                    f"    {d.timeframe}: unchanged={d.unchanged} changed={d.changed} "
                    f"added={d.added} removed={d.removed}"
                )
            if args.apply:
                regenerate(db, instrument, now)
                print("    regenerated")

        if not args.apply and dirty_instruments:
            print(f"{dirty_instruments} instrument(s) need regeneration; re-run with --apply")
        print(f"done: {dirty_instruments} instrument(s) {'changed' if args.apply else 'to change'}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
