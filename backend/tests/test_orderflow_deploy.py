"""The OrderFlow module on a server (OF-1301, OF-1302): backup, restart policy, no orders."""

from __future__ import annotations

import ast
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts import orderflow_backup as backup

ROOT = Path(__file__).resolve().parents[2]  # the repository; the backend alone in a container
APP = Path(__file__).resolve().parents[1] / "app"


def _file(folder: Path, name: str, size: int) -> Path:
    path = folder / "binance_usdm" / "XAUUSDT" / "2026-12-25" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def test_a_backup_copies_each_finished_file_once_and_leaves_the_open_one(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "backup"
    first = _file(raw, "17-depth-aaa.parquet", 100)
    _file(raw, "18-depth-bbb.part", 50)  # still being written
    assert backup.copy_recordings(raw, target) == (1, 0)
    copy = target / first.relative_to(raw)
    assert copy.read_bytes() == first.read_bytes()
    assert not list(target.rglob("*.part")) and not list(target.rglob("*.copying"))
    # A second run adds only what is new.
    _file(raw, "18-depth-bbb.parquet", 70)
    assert backup.copy_recordings(raw, target) == (1, 1)
    assert backup.copy_recordings(raw, target) == (0, 2)


def test_a_copy_that_differs_in_size_is_made_again(tmp_path):
    raw, target = tmp_path / "raw", tmp_path / "backup"
    source = _file(raw, "17-depth-aaa.parquet", 100)
    backup.copy_recordings(raw, target)
    (target / source.relative_to(raw)).write_bytes(b"cut")  # a copy that was cut off
    assert backup.copy_recordings(raw, target) == (1, 0)
    assert (target / source.relative_to(raw)).stat().st_size == 100


def test_the_password_goes_in_the_environment_and_not_on_the_command_line(tmp_path):
    argv, env = backup.dump_command(
        "postgresql+psycopg://algo:s3cret@db:5433/algo", tmp_path / "a.dump"
    )
    assert argv == ["pg_dump", "-Fc", "-f", str(tmp_path / "a.dump"), "algo"]
    assert env == {"PGHOST": "db", "PGPORT": "5433", "PGUSER": "algo", "PGPASSWORD": "s3cret"}
    assert "s3cret" not in " ".join(argv)


def test_only_the_oldest_dumps_are_removed_and_other_files_stay(tmp_path):
    for day in range(1, 6):
        (tmp_path / f"algo_2026120{day}_030000.dump").write_text("d")
    (tmp_path / "notes.txt").write_text("mine")
    removed = backup.prune(tmp_path, keep=2)
    assert [p.name for p in removed] == [f"algo_2026120{d}_030000.dump" for d in (1, 2, 3)]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "algo_20261204_030000.dump",
        "algo_20261205_030000.dump",
        "notes.txt",
    ]


def test_a_failed_dump_leaves_no_file_and_does_not_show_the_password(tmp_path, monkeypatch):
    seen = {}

    def fake(argv, env, capture_output, text):
        seen["env"] = env
        Path(argv[3]).write_text("half")  # pg_dump had started to write
        return subprocess.CompletedProcess(argv, 1, "", "connection refused")

    monkeypatch.setattr(backup.subprocess, "run", fake)
    with pytest.raises(SystemExit) as stop:
        backup.dump_database(
            "postgresql://u:topsecret@h/db", tmp_path, datetime(2026, 12, 26, tzinfo=UTC)
        )
    assert "connection refused" in str(stop.value) and "topsecret" not in str(stop.value)
    assert seen["env"]["PGPASSWORD"] == "topsecret"
    assert list(tmp_path.iterdir()) == []


def test_a_good_dump_is_named_by_its_time(tmp_path, monkeypatch):
    def fake(argv, env, capture_output, text):
        Path(argv[3]).write_text("dump")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(backup.subprocess, "run", fake)
    out = backup.dump_database(
        "postgresql://u:p@h/db", tmp_path, datetime(2026, 12, 26, 3, 4, 5, tzinfo=UTC)
    )
    assert out.name == "algo_20261226_030405.dump" and out.read_text() == "dump"


@pytest.mark.skipif(
    not (ROOT / "infra").is_dir(), reason="the repository's infra folder is not here"
)
def test_the_production_file_keeps_the_recordings_and_restarts_everything():
    text = (ROOT / "infra" / "docker-compose.prod.yml").read_text()
    # The backend's volume list is replaced in this file; the recordings must stay in it, or they
    # are lost with the container.
    assert "../data/orderflow:/data/orderflow" in text
    # db, redis, backend and frontend: each comes back after a reboot or a crash.
    lines = [line.strip() for line in text.splitlines()]
    assert lines.count("restart: unless-stopped") == 4
    assert "5432" not in text and "6379" not in text  # no published port of the database or redis


def _imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def test_no_order_flow_code_can_reach_a_broker_or_an_order():
    forbidden = (
        "app.brokers", "app.mt5", "app.paper.service", "app.paper.engine", "app.live.runner",
        "app.live.steps", "app.live.fills", "app.live.flattrade_api", "app.india_orderflow",
    )  # fmt: skip
    mine = [
        *(APP / "orderflow").rglob("*.py"),
        *(p for p in (APP / "api").glob("orderflow_*.py")),
        APP / "ai" / "orderflow_analysis.py",
        APP / "strategies" / "orderflow.py",
    ]
    assert len(mine) > 20
    bad = {
        f"{path.relative_to(APP)} imports {name}"
        for path in mine
        for name in _imports(path)
        if any(name == f or name.startswith(f + ".") for f in forbidden)
    }
    assert not bad
