"""Database backup and restore (T-02). The PostgreSQL tools are replaced by small stand-ins on
PATH, so the arguments, the pipe and the exit codes are the real ones; no server is used. A restore
against a real server was walked by hand (docs/23)."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from scripts import db_backup

URL = "postgresql+psycopg://algo:s3cret@db:5432/algo"
KEEP_SCRIPT = 'while [ "$1" != "-f" ]; do shift; done; cp "$2"'  # copy the file psql was given
SCRIPT = [
    "SET statement_timeout = 0;",
    "SET transaction_timeout = 0;",
    "CREATE TABLE t (note text);",
    "COPY t (note) FROM stdin;",
    "SET transaction_timeout = 0;",  # a row of data that looks like the setting
    "\\.",
]


def test_only_the_setting_at_the_top_is_left_out():
    lines = [f"{line}\n".encode() for line in SCRIPT]
    kept = [line.decode().rstrip("\n") for line in db_backup.portable_sql(lines)]
    assert kept == [SCRIPT[0], *SCRIPT[2:]]


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """Stand-ins for the PostgreSQL tools. Each notes how it was called; psql keeps its input."""
    if sys.platform == "win32":
        pytest.skip("the stand-ins are shell scripts")
    folder = tmp_path / "bin"
    folder.mkdir()
    (tmp_path / "script.sql").write_text("".join(f"{line}\n" for line in SCRIPT))

    def make(name: str, body: str) -> None:
        path = folder / name
        path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{tmp_path}/calls"\n{body}\n')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    make("pg_restore", f'cat "{tmp_path}/script.sql"')
    make("createdb", "exit 0")
    make(
        "psql", f'case "$*" in *pg_database*) exit 0;; esac\n{KEEP_SCRIPT} "{tmp_path}/loaded.sql"'
    )
    monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
    return make


def _dump(tmp_path: Path) -> Path:
    path = tmp_path / "a.dump"
    path.write_bytes(b"dump")
    return path


def test_a_restore_makes_the_database_and_loads_it_in_one_transaction(tmp_path, tools):
    db_backup.restore(URL, _dump(tmp_path), "algo_check")
    calls = (tmp_path / "calls").read_text()
    assert "createdb algo_check" in calls
    assert "--single-transaction -d algo_check" in calls and "ON_ERROR_STOP=1" in calls
    assert "s3cret" not in calls
    loaded = (tmp_path / "loaded.sql").read_text().splitlines()
    assert loaded == [SCRIPT[0], *SCRIPT[2:]]


def test_the_apps_own_database_is_not_restored_over_by_accident(tmp_path, tools):
    with pytest.raises(SystemExit, match="the app's own database"):
        db_backup.restore(URL, _dump(tmp_path), "algo")
    assert not (tmp_path / "calls").exists()  # nothing was run
    db_backup.restore(URL, _dump(tmp_path), "algo", replace_app_database=True)
    assert "createdb algo" in (tmp_path / "calls").read_text()


@pytest.mark.parametrize("name", ["bad-name", "1algo", "a'; drop database algo; --", ""])
def test_a_database_name_that_is_not_plain_is_refused(tmp_path, tools, name):
    with pytest.raises(SystemExit, match="a database name"):
        db_backup.restore(URL, _dump(tmp_path), name)


def test_an_error_while_loading_is_reported_as_nothing_restored(tmp_path, tools):
    tools("psql", 'case "$*" in *pg_database*) exit 0;; esac\necho boom >&2\nexit 3')
    with pytest.raises(SystemExit, match="nothing was restored. psql: boom"):
        db_backup.restore(URL, _dump(tmp_path), "algo_check")


def test_an_unreadable_dump_is_reported_as_nothing_restored(tmp_path, tools):
    tools("pg_restore", "echo 'not a dump' >&2\nexit 1")
    with pytest.raises(SystemExit, match="nothing was restored. pg_restore: not a dump"):
        db_backup.restore(URL, _dump(tmp_path), "algo_check")
    assert not (tmp_path / "loaded.sql").exists()  # psql was never given the part that was read


def test_backup_writes_a_dump_and_keeps_only_the_newest(tmp_path, tools, monkeypatch, capsys):
    tools("pg_dump", 'echo data > "$3"')
    out = tmp_path / "out"
    out.mkdir()
    (out / "algo_20200101_000000.dump").write_text("old")
    monkeypatch.setattr(
        "app.core.config.get_settings", lambda: type("S", (), {"database_url": URL})
    )
    db_backup.main(["backup", "--to", str(out), "--keep", "1"])
    (kept,) = list(out.iterdir())
    assert kept.name != "algo_20200101_000000.dump"
    assert "s3cret" not in capsys.readouterr().out
