"""Copy the OrderFlow recordings and a dump of the database to a backup folder (OF-1302).

    python -m scripts.orderflow_backup --to D:\\backups\\orderflow
    python -m scripts.orderflow_backup --to /backups --data /data/orderflow --keep 14 --no-database

Finished Parquet files are copied once and never changed afterwards, so each run only adds the new
ones; a file that is still being written (`.part`) waits for the next run. The database dump is
made with `pg_dump` if it is installed. The password is handed over in the environment, never on
the command line, and nothing here prints it. Restoring is a decision for a person, not a script:

    pg_restore --clean --if-exists -d <database> algo_<time>.dump
    and copy the `raw` folder back under the data folder.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

DUMP = "algo_{stamp}.dump"


def copy_recordings(raw: Path, target: Path) -> tuple[int, int]:
    """Copy finished files that are not in the target yet (or differ in size). (copied, kept)."""
    copied = kept = 0
    for source in sorted(raw.rglob("*.parquet")):
        goal = target / source.relative_to(raw)
        if goal.is_file() and goal.stat().st_size == source.stat().st_size:
            kept += 1
            continue
        goal.parent.mkdir(parents=True, exist_ok=True)
        waiting = goal.with_suffix(".copying")
        shutil.copy2(source, waiting)
        waiting.replace(goal)  # a cut-off copy never has the name of a good one
        copied += 1
    return copied, kept


def dump_command(url: str, out: Path) -> tuple[list[str], dict[str, str]]:
    """The `pg_dump` call for a SQLAlchemy address; the password only in the environment."""
    parsed = make_url(url)
    env = {"PGHOST": parsed.host or "localhost", "PGPORT": str(parsed.port or 5432)}
    if parsed.username:
        env["PGUSER"] = parsed.username
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    argv = ["pg_dump", "-Fc", "-f", str(out), parsed.database or "algo"]
    return argv, env


def prune(folder: Path, keep: int) -> list[Path]:
    """Remove the oldest dumps this script made, keeping the newest `keep`."""
    dumps = sorted(folder.glob(DUMP.format(stamp="*")))
    old = dumps[: max(0, len(dumps) - keep)]
    for path in old:
        path.unlink()
    return old


def dump_database(url: str, folder: Path, now: datetime) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / DUMP.format(stamp=f"{now:%Y%m%d_%H%M%S}")
    argv, extra = dump_command(url, out)
    done = subprocess.run(argv, env={**os.environ, **extra}, capture_output=True, text=True)
    if done.returncode != 0:
        out.unlink(missing_ok=True)
        # pg_dump's own message names the problem and does not hold the password.
        raise SystemExit(f"pg_dump failed: {done.stderr.strip()[-400:]}")
    return out


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Back up the OrderFlow recordings and database.")
    parser.add_argument("--to", type=Path, required=True, help="the backup folder")
    parser.add_argument("--data", type=Path, help="the data folder (default: the app's setting)")
    parser.add_argument("--keep", type=int, default=14, help="database dumps to keep")
    parser.add_argument("--no-database", action="store_true")
    args = parser.parse_args(argv)
    from app.core.config import get_settings

    settings = get_settings()
    raw = (args.data or Path(settings.orderflow_data_dir)) / "raw"
    if not raw.is_dir():
        sys.exit(f"no recordings folder at {raw}")
    copied, kept = copy_recordings(raw, args.to / "orderflow" / "raw")
    print(f"recordings: {copied} copied, {kept} already there")
    if args.no_database:
        return
    if shutil.which("pg_dump") is None:
        sys.exit("pg_dump is not installed here, so the database was not dumped (--no-database)")
    out = dump_database(settings.database_url, args.to / "database", datetime.now(UTC))
    removed = prune(args.to / "database", args.keep)
    print(f"database: {out.name} written, {len(removed)} old dump(s) removed")


if __name__ == "__main__":
    main()
