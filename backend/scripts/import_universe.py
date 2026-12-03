"""Import the instrument universe (NSE EQ series).

The indices are imported from the broker's index lists by the contract-file refresh (D119); add
--sample-indices to also create the ten-name offline sample.

Run inside the backend container:
  docker compose -f infra/docker-compose.yml exec backend python -m scripts.import_universe
Offline: add --file path/to/EQUITY_L.csv
"""

from __future__ import annotations

import argparse
import urllib.request
from pathlib import Path

from app.data.universe import (
    NSE_EQUITY_LIST_URL,
    index_specs,
    parse_nse_equity_list,
    upsert_instruments,
)
from app.db.base import SessionLocal

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)


def download_equity_list(url: str = NSE_EQUITY_LIST_URL) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "text/csv,*/*"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig")


def main() -> None:
    parser = argparse.ArgumentParser(description="Import the instrument universe.")
    parser.add_argument("--file", help="read EQUITY_L.csv from this path instead of downloading it")
    parser.add_argument(
        "--sample-indices", action="store_true", help="also add the offline sample indices"
    )
    args = parser.parse_args()

    text = Path(args.file).read_text(encoding="utf-8-sig") if args.file else download_equity_list()
    specs = parse_nse_equity_list(text) + (index_specs() if args.sample_indices else [])

    db = SessionLocal()
    try:
        created, updated = upsert_instruments(db, specs)
    finally:
        db.close()
    print(f"parsed {len(specs)} instruments; created {created}, updated {updated}")


if __name__ == "__main__":
    main()
