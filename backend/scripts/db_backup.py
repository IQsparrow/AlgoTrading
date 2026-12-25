"""Back up the database, and restore a dump into a database you name (D20, T-02).

    python -m scripts.db_backup backup [--to FOLDER] [--keep 14]
    python -m scripts.db_backup restore FILE --into DATABASE

With Docker, run it in the backend container:
`docker compose -f infra/docker-compose.yml exec backend python -m scripts.db_backup backup`.
Without Docker, PostgreSQL's `pg_dump`, `pg_restore`, `psql` and `createdb` must be on PATH.

A dump holds everything in the database, password hashes and encrypted broker keys included. The
keys can only be read with `CREDENTIALS_KEY` from `.env`, which is not in the dump: keep a copy of
it somewhere else. The password of the database goes to the tools in the environment, never on the
command line, and nothing here prints it.

A restore is all or nothing: the first error undoes the whole of it. Restoring over the app's own
database needs `--replace-app-database`, with the app stopped.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from scripts.orderflow_backup import dump_command, dump_database, prune

DATABASE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
# pg_restore 17 and later writes this whatever the server is; a server before 17 refuses it.
NEWER_SETTING = b"SET transaction_timeout = 0;"


def portable_sql(lines: Iterable[bytes]) -> Iterator[bytes]:
    """The restore script without the setting an older server does not know. Only the settings at
    the top are looked at, so a row of data can never be taken for one."""
    preamble = True
    for line in lines:
        if preamble and line.rstrip() == NEWER_SETTING:
            continue
        if line.startswith((b"CREATE ", b"COPY ")):
            preamble = False
        yield line


def _need(*tools: str) -> None:
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        sys.exit(f"not installed or not on PATH: {', '.join(missing)}")


def restore(url: str, dump: Path, into: str, *, replace_app_database: bool = False) -> None:
    if not DATABASE_NAME.fullmatch(into):
        sys.exit("a database name is letters, digits and underscores, not starting with a digit")
    if not dump.is_file():
        sys.exit(f"no dump file at {dump}")
    if into == (make_url(url).database or "algo") and not replace_app_database:
        sys.exit(
            f"{into} is the app's own database. Restore into another name to check the dump, or "
            "stop the app and add --replace-app-database."
        )
    _need("pg_restore", "psql", "createdb")
    env = {**os.environ, **dump_command(url, dump)[1]}
    found = subprocess.run(
        ["psql", "-X", "-Atc", f"select 1 from pg_database where datname = '{into}'", "postgres"],
        env=env,
        capture_output=True,
        text=True,
    )
    if found.returncode != 0:
        sys.exit(f"cannot reach the database server: {found.stderr.strip()[-400:]}")
    if found.stdout.strip() != "1":
        made = subprocess.run(["createdb", into], env=env, capture_output=True, text=True)
        if made.returncode != 0:
            sys.exit(f"createdb failed: {made.stderr.strip()[-400:]}")

    # The whole script is written to a file before anything is loaded: fed through a pipe, a run
    # that was stopped half-way would look like the end of the script and be committed.
    with tempfile.TemporaryDirectory() as workspace:
        script = Path(workspace) / "restore.sql"
        _write_script(dump, script, env)
        load = subprocess.run(
            ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction"]
            + ["-d", into, "-f", str(script)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    if load.returncode != 0:
        sys.exit(f"nothing was restored. psql: {load.stderr.strip()[-600:]}")


def _write_script(dump: Path, script: Path, env: dict[str, str]) -> None:
    """The dump as SQL, ready for this server. Ends the run if the dump cannot be read."""
    with tempfile.TemporaryFile() as errors, script.open("wb") as out:
        read = subprocess.Popen(
            ["pg_restore", "--clean", "--if-exists", "--no-owner", "-f", "-", str(dump)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=errors,
        )
        assert read.stdout is not None
        out.writelines(portable_sql(read.stdout))
        if read.wait() != 0:
            errors.seek(0)
            message = errors.read().decode(errors="replace").strip()[-600:]
            sys.exit(f"nothing was restored. pg_restore: {message}")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Back up and restore the database.")
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("backup", help="write a dump")
    make.add_argument("--to", type=Path, help="folder (default: BACKUP_DIR, else ./backups)")
    make.add_argument("--keep", type=int, default=14, help="dumps to keep in that folder")
    back = commands.add_parser("restore", help="load a dump into a database")
    back.add_argument("file", type=Path)
    back.add_argument("--into", required=True, help="database to restore into; made if missing")
    back.add_argument("--replace-app-database", action="store_true")
    args = parser.parse_args(argv)
    from app.core.config import get_settings

    url = get_settings().database_url
    if args.command == "restore":
        restore(url, args.file, args.into, replace_app_database=args.replace_app_database)
        print(f"restored {args.file.name} into {args.into}")
        return
    if args.keep < 1:
        sys.exit("--keep must be at least 1")
    _need("pg_dump")
    folder = args.to or Path(os.environ.get("BACKUP_DIR") or "backups")
    out = dump_database(url, folder, datetime.now(UTC))
    removed = prune(folder, args.keep)
    print(f"{out} written ({out.stat().st_size // 1024} KB), {len(removed)} old dump(s) removed")


if __name__ == "__main__":
    main()
