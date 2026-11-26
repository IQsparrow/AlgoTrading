"""Inspect a user-supplied F&O file without importing anything (D62).

Prints the delimiter, the header, the first rows, and which known layout matches. For a bhavcopy
file it also reports how many rows parse. Nothing is written to the database.

Run: python -m scripts.inspect_fno_file PATH
"""

from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path

from app.data.adapters.bhavcopy import delimiter_of, parse_bhavcopy
from app.fno.layouts import SCRIP_MASTER_CSV, UDIFF_BHAVCOPY

CONTRACT_CSV_COLUMNS = ("timestamp", "open", "high", "low", "close", "volume")
PREVIEW_ROWS = 3
MAX_CELL = 60


def _missing(headers: list[str], required: list[str]) -> list[str]:
    return [column for column in required if column not in headers]


def _layouts(headers: list[str]) -> list[tuple[str, list[str]]]:
    return [
        ("UDiFF bhavcopy (UDIFF_BHAVCOPY)", _missing(headers, list(UDIFF_BHAVCOPY.values()))),
        ("scrip master CSV (SCRIP_MASTER_CSV)", _missing(headers, list(SCRIP_MASTER_CSV.values()))),
        ("intraday CSV (CSV adapter)", _missing(headers, list(CONTRACT_CSV_COLUMNS))),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    text = args.path.read_text(encoding="utf-8", errors="replace")
    delimiter = delimiter_of(text)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    headers = [h.strip() for h in (rows[0] if rows else [])]

    print(f"file: {args.path.name} ({args.path.stat().st_size} bytes)")
    print(f"delimiter: {delimiter!r}")
    print(f"header ({len(headers)} columns): {headers}")
    print(f"first {PREVIEW_ROWS} data rows:")
    for row in rows[1 : 1 + PREVIEW_ROWS]:
        print("  " + " | ".join(cell[:MAX_CELL] for cell in row))

    print("layouts:")
    matches = []
    for name, missing in _layouts(headers):
        if missing:
            print(f"  - {name}: missing {missing}")
        else:
            print(f"  - {name}: MATCHES")
            matches.append(name)
    if not matches:
        print("no known layout matches; the importer would refuse this file")

    if any(name.startswith("UDiFF") for name in matches):
        parsed, rejected = parse_bhavcopy(text, args.path.name)
        kinds = sorted({row.kind for row in parsed})
        print(f"bhavcopy rows: {len(parsed)} parsed, {rejected} rejected; kinds {kinds}")
        for row in parsed[:PREVIEW_ROWS]:
            print(f"  {row.symbol} lot {row.lot_size} close {row.bar.close}")


if __name__ == "__main__":
    main()
