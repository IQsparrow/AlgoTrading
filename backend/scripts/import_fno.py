"""Import user-supplied F&O files: scrip master first, then bhavcopy.

Scrip master sets the lot sizes bhavcopy must match. Refused contracts are listed, not written.
Run: python -m scripts.import_fno --scrip-master FILE --snapshot-date YYYY-MM-DD
     python -m scripts.import_fno --bhavcopy-dir DIR     (default: fno_data_dir/bhavcopy)
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from app.core.config import get_settings
from app.data.adapters.bhavcopy import import_bhavcopy
from app.data.provision import WINDOW_END, WINDOW_START
from app.db.base import SessionLocal
from app.fno.scrip_master import import_scrip_master, parse_scrip_master
from app.fno.underlyings import link_spots, sync_underlyings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--scrip-master", type=Path, help="scrip master CSV file")
    parser.add_argument("--snapshot-date", type=date.fromisoformat, help="YYYY-MM-DD capture date")
    parser.add_argument("--bhavcopy-dir", type=Path, help="folder of bhavcopy files")
    args = parser.parse_args()
    if args.scrip_master and args.snapshot_date is None:
        parser.error("--snapshot-date is required with --scrip-master")
    bhav_dir = args.bhavcopy_dir or Path(get_settings().fno_data_dir) / "bhavcopy"

    with SessionLocal() as db:
        if args.scrip_master:
            parsed = parse_scrip_master(
                args.scrip_master.read_text(encoding="utf-8"), args.scrip_master.name
            )
            scrip = import_scrip_master(db, parsed, args.snapshot_date)
            sync_underlyings(db, parsed, args.snapshot_date)
            link_spots(db)
            db.commit()
            print(
                f"scrip master: {len(parsed.rows)} derivatives, {parsed.ignored} ignored, "
                f"{parsed.rejected} rejected; contracts created {scrip.contracts_created}, "
                f"updated {scrip.contracts_updated}; lot rows {scrip.lot_rows_written}; "
                f"snapshot {scrip.snapshot}"
            )
        report = import_bhavcopy(db, bhav_dir, window_start=WINDOW_START, window_end=WINDOW_END)
        print(
            f"bhavcopy {bhav_dir}: {report.files} files, {report.rows_rejected} rows rejected; "
            f"contracts created {report.contracts_created}, ingested {report.contracts_ingested}, "
            f"bars inserted {report.bars_inserted}, refused {len(report.refused)}"
        )
        for reason in report.refused[:20]:
            print(f"  refused: {reason}")


if __name__ == "__main__":
    main()
