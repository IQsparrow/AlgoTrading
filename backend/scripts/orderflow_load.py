"""How much the OrderFlow engines can take, and how a running server behaves over time (OF-1301).

    python -m scripts.orderflow_load replay                  # all recorded time, as fast as it goes
    python -m scripts.orderflow_load replay --passes 3 --from 2026-12-25T16:00:00+00:00
    python -m scripts.orderflow_load stats --hours 24 --out /data/orderflow/load-stats.jsonl
    python -m scripts.orderflow_load report /data/orderflow/load-stats.jsonl

`replay` feeds the recorded events of one contract through the live engines without any clock
and says how many events a second they take in, against the busiest second ever recorded. Several
passes show whether memory stays flat. `stats` samples the running server (Linux): memory, CPU,
open files and free disk, for as long as you let it. `report` sums a stats file up. No price and no
trade is written anywhere; the replay only reads the recordings.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median
from typing import Any

from app.orderflow.flow import HOUR, MINUTE
from app.orderflow.recorded import Event, Part
from app.orderflow.replay import ReplayEngine
from app.orderflow.types import InstrumentSpec

SLICE_MS = MINUTE  # recorded time between two timings
MARKERS = ("uvicorn", "multiprocessing.spawn")  # what the server's process says about itself


# --- measuring -----------------------------------------------------------------------------


def rss_mb() -> float | None:
    """Memory held by this process now (Linux); None elsewhere rather than a guess."""
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return round(pages * os.sysconf("SC_PAGE_SIZE") / 1e6, 1)


def percentile(values: list[float], share: float) -> float:
    """The value below which `share` (0 to 1) of the values lie; the nearest one that exists."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, max(0, math.ceil(share * len(ordered)) - 1))]


@dataclass
class Arrivals:
    """What the recording asks of the engines: events by kind and by second."""

    kinds: Counter[str] = field(default_factory=Counter)
    seconds: Counter[int] = field(default_factory=Counter)

    def count(self, events: Iterable[Event]) -> Iterator[Event]:
        for event in events:
            self.kinds[event[1]] += 1
            self.seconds[event[0] // 1000] += 1
            yield event

    @property
    def total(self) -> int:
        return sum(self.kinds.values())

    def busiest(self, seconds: int = 1) -> int:
        """The most events in any window of `seconds` seconds; quiet seconds count as zero."""
        if not self.seconds:
            return 0
        first, last = min(self.seconds), max(self.seconds)
        window = best = sum(
            self.seconds[s] for s in range(first, min(last, first + seconds - 1) + 1)
        )
        for start in range(first + 1, last - seconds + 2):
            window += self.seconds[start + seconds - 1] - self.seconds[start - 1]
            best = max(best, window)
        return best


@dataclass
class Pass:
    recorded_seconds: float
    wall_seconds: float
    events: int
    depth: int
    busiest_second: int
    busiest_minute: int
    slowest_slice_ms: float
    slice_p95_ms: float
    rss_start_mb: float | None
    rss_end_mb: float | None
    rss_each_hour_mb: list[float] = field(default_factory=list)  # at each hour of recorded time

    @property
    def speed(self) -> float:
        """Recorded seconds worked through in one second of the clock."""
        return self.recorded_seconds / self.wall_seconds if self.wall_seconds else 0.0

    @property
    def events_per_second(self) -> float:
        return self.events / self.wall_seconds if self.wall_seconds else 0.0

    @property
    def headroom(self) -> float:
        """How many times the busiest recorded second the engines could take in."""
        return self.events_per_second / self.busiest_second if self.busiest_second else 0.0


def run_pass(spec: InstrumentSpec, found: list[Part], start_ms: int, end_ms: int) -> Pass:
    """One replay of the recording through the live engines, timed slice by slice."""
    seen = Arrivals()
    rss_start = rss_mb()
    engine = ReplayEngine(spec, found, start_ms)
    engine._events = seen.count(engine._events)
    engine._next = next(engine._events, None)
    slices: list[float] = []
    hourly: list[float] = []
    began = time.perf_counter()
    at = start_ms
    while at < end_ms:
        at = min(end_ms, at + SLICE_MS)
        tick = time.perf_counter()
        engine.advance(at)
        slices.append((time.perf_counter() - tick) * 1000)
        if (at - start_ms) % HOUR == 0 and (now := rss_mb()) is not None:
            hourly.append(now)
    wall = time.perf_counter() - began
    return Pass(
        recorded_seconds=(end_ms - start_ms) / 1000,
        wall_seconds=wall,
        events=seen.total,
        depth=seen.kinds["depth"],
        busiest_second=seen.busiest(1),
        busiest_minute=seen.busiest(60),
        slowest_slice_ms=max(slices, default=0.0),
        slice_p95_ms=percentile(slices, 0.95),
        rss_start_mb=rss_start,
        rss_end_mb=rss_mb(),
        rss_each_hour_mb=hourly,
    )


def replay_report(passes: list[Pass]) -> dict[str, Any]:
    """What the passes add up to. With three passes or more, memory growth is taken from the
    second to the last, because the first fills caches that later ones reuse."""
    best = min(passes, key=lambda p: p.wall_seconds)
    hours = passes[0].rss_each_hour_mb
    first, last = passes[0], passes[-1]
    settled = passes[1] if len(passes) > 2 else first  # the first pass fills caches that stay
    growth = (
        None
        if settled.rss_end_mb is None or last.rss_end_mb is None
        else round(last.rss_end_mb - settled.rss_end_mb, 1)
    )
    return {
        "passes": len(passes),
        "recorded_hours": round(best.recorded_seconds / HOUR * 1000, 2),
        "events": best.events,
        "depth_changes": best.depth,
        "seconds_for_the_fastest_pass": round(best.wall_seconds, 2),
        "times_real_time": round(best.speed),
        "events_per_second": round(best.events_per_second),
        "busiest_second_recorded": best.busiest_second,
        "busiest_minute_recorded": best.busiest_minute,
        "times_the_busiest_second": round(best.headroom, 1),
        "slowest_minute_ms": round(max(p.slowest_slice_ms for p in passes), 1),
        "minute_p95_ms": round(max(p.slice_p95_ms for p in passes), 1),
        "memory_after_first_pass_mb": first.rss_end_mb,
        "memory_after_last_pass_mb": last.rss_end_mb,
        "memory_growth_between_passes_mb": growth,
        "memory_per_recorded_hour_mb": (
            round(slope(list(range(1, len(hours) + 1)), hours), 1) if len(hours) > 1 else None
        ),
    }


# --- the running server ----------------------------------------------------------------------


def process_ids(root: Path = Path("/proc")) -> list[int]:
    """The processes that say they are the server (several, when it reloads by itself)."""
    out = []
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if any(mark in command for mark in MARKERS):
            out.append(int(entry.name))
    return out


def cpu_ticks(stat: str) -> int:
    """User and system time of a process, from its /proc line. The name may hold spaces and )."""
    fields = stat[stat.rindex(")") + 2 :].split()
    return int(fields[11]) + int(fields[12])  # utime, stime: fields 14 and 15 of the whole line


def memory_of(pid: int, root: Path = Path("/proc")) -> float:
    pages = int((root / str(pid) / "statm").read_text().split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") / 1e6


def folder_mb(folder: Path) -> float:
    total = 0
    for path in folder.rglob("*"):
        try:
            total += path.stat().st_size if path.is_file() else 0
        except OSError:
            pass  # a file that was just renamed
    return round(total / 1e6, 1)


def sample(data: Path, root: Path = Path("/proc")) -> tuple[dict[str, Any], int]:
    """One line about the biggest server process, and its CPU time so far (for the next line)."""
    pids = process_ids(root)
    if not pids:
        raise SystemExit("no server process found (looked for uvicorn)")
    pid = max(pids, key=lambda p: memory_of(p, root))
    ticks = cpu_ticks((root / str(pid) / "stat").read_text())
    line = {
        "at": int(time.time() * 1000),
        "pid": pid,
        "memory_mb": round(memory_of(pid, root), 1),
        "cpu_percent": None,
        "open_files": len(os.listdir(root / str(pid) / "fd")),
        "free_gb": round(shutil.disk_usage(data).free / 1e9, 2),
        "recordings_mb": folder_mb(data / "raw") if (data / "raw").is_dir() else 0.0,
    }
    return line, ticks


def cpu_percent(before: tuple[int, int, float], pid: int, ticks: int, now: float) -> float | None:
    """CPU use between two samples of the same process; `before` is (pid, ticks, clock)."""
    if before[0] != pid or now <= before[2]:
        return None
    return round(100 * (ticks - before[1]) / os.sysconf("SC_CLK_TCK") / (now - before[2]), 2)


def watch(seconds: float, every: float, data: Path, out: Path) -> None:
    """Sample until the time is up or Ctrl+C. An old file is added to; a restart shows as a gap."""
    before: tuple[int, int, float] = (0, 0, 0.0)
    began = time.monotonic()
    with out.open("a") as file:
        while time.monotonic() - began < seconds:
            line, ticks = sample(data)
            now = time.monotonic()
            line["cpu_percent"] = cpu_percent(before, line["pid"], ticks, now)
            before = (line["pid"], ticks, now)
            file.write(json.dumps(line) + "\n")
            file.flush()
            time.sleep(every)


def slope(xs: list[float], ys: list[float]) -> float:
    """Least squares: how much y changes for one unit of x."""
    n = len(xs)
    if n < 2:
        return 0.0
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    spread = sum((x - mean_x) ** 2 for x in xs)
    return (
        0.0
        if spread == 0
        else sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / spread
    )


def stats_report(lines: list[dict[str, Any]], settle_hours: float = 1.0) -> dict[str, Any]:
    """What a stats file says. The first hour is left out of the memory trend: caches fill then.
    A change of process (a restart) starts a new stretch; the trend is read from the longest."""
    if not lines:
        return {"samples": 0}
    lines = sorted(lines, key=lambda x: x["at"])
    stretches: list[list[dict[str, Any]]] = [[lines[0]]]
    for line in lines[1:]:
        if line["pid"] == stretches[-1][-1]["pid"]:
            stretches[-1].append(line)
        else:
            stretches.append([line])
    longest = max(stretches, key=lambda s: s[-1]["at"] - s[0]["at"])
    start = longest[0]["at"] + settle_hours * HOUR
    settled = [x for x in longest if x["at"] >= start]
    hours = (lines[-1]["at"] - lines[0]["at"]) / HOUR
    cpu = [x["cpu_percent"] for x in lines if x.get("cpu_percent") is not None]
    memory = [x["memory_mb"] for x in lines]
    trend = None
    if len(settled) >= 2:
        trend = round(
            slope([(x["at"] - start) / HOUR for x in settled], [x["memory_mb"] for x in settled]), 3
        )
    days = hours / 24
    return {
        "samples": len(lines),
        "hours": round(hours, 2),
        "restarts": len(stretches) - 1,
        "longest_stretch_hours": round((longest[-1]["at"] - longest[0]["at"]) / HOUR, 2),
        "memory_mb": {"min": min(memory), "median": median(memory), "max": max(memory)},
        "memory_trend_mb_per_hour_after_the_first_hour": trend,
        "cpu_percent": (
            {"median": median(cpu), "p95": percentile(cpu, 0.95), "max": max(cpu)} if cpu else None
        ),
        "open_files": {"first": lines[0]["open_files"], "last": lines[-1]["open_files"]},
        "free_gb_lowest": min(x["free_gb"] for x in lines),
        "recordings_mb_per_day": (
            round((lines[-1]["recordings_mb"] - lines[0]["recordings_mb"]) / days, 1)
            if days >= 0.5
            else None
        ),
    }


# --- commands --------------------------------------------------------------------------------


def _replay(args: argparse.Namespace) -> None:
    from sqlalchemy import func, select

    from app.core.config import get_settings
    from app.db.base import SessionLocal
    from app.db.models import OfFile, OfInstrument, OfRecording
    from app.orderflow.backtest import recorded
    from app.orderflow.history import spec_of
    from app.orderflow.recorder import Limits

    folder = Limits.of(get_settings()).folder
    with SessionLocal() as db:
        rows = db.scalars(select(OfInstrument).where(OfInstrument.simulated.is_(False))).all()
        row = next((r for r in rows if f"{r.venue}:{r.symbol}" == args.instrument), None)
        if row is None:
            sys.exit(
                f"no recorded instrument {args.instrument}; known: "
                + ", ".join(f"{r.venue}:{r.symbol}" for r in rows)
            )
        low, high = db.execute(
            select(func.min(OfFile.first_ms), func.max(OfFile.last_ms))
            .join(OfRecording, OfRecording.id == OfFile.session_id)
            .where(OfRecording.instrument_id == row.id)
        ).one()
        if low is None:
            sys.exit("nothing is recorded for it")
        start = int(datetime.fromisoformat(args.start).timestamp() * 1000) if args.start else low
        end = int(datetime.fromisoformat(args.end).timestamp() * 1000) if args.end else high
        spec = spec_of(row)
        found = recorded(db, folder, row.id, start, end)
        passes = []
        for number in range(1, args.passes + 1):
            passes.append(run_pass(spec, found, start, end))
            done = passes[-1]
            print(
                f"pass {number}: {done.events} events in {done.wall_seconds:.2f} s, "
                f"memory {done.rss_end_mb} MB",
                file=sys.stderr,
            )
    print(
        json.dumps({**replay_report(passes), "pass_detail": [asdict(p) for p in passes]}, indent=2)
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the OrderFlow engines and the server.")
    sub = parser.add_subparsers(dest="command", required=True)
    replay = sub.add_parser("replay", help="replay recorded time as fast as the engines go")
    replay.add_argument("--instrument", default="binance_usdm:XAUUSDT")
    replay.add_argument("--from", dest="start", help="ISO time, UTC; default: the first recording")
    replay.add_argument("--to", dest="end", help="ISO time, UTC; default: the last recording")
    replay.add_argument("--passes", type=int, default=2)
    stats = sub.add_parser("stats", help="sample the running server (Linux)")
    stats.add_argument("--hours", type=float, default=1)
    stats.add_argument("--every", type=float, default=60, help="seconds between samples")
    stats.add_argument("--data", type=Path, default=Path("/data/orderflow"))
    stats.add_argument("--out", type=Path, default=Path("orderflow_load_stats.jsonl"))
    show = sub.add_parser("report", help="sum up a stats file")
    show.add_argument("file", type=Path)
    args = parser.parse_args()
    if args.command == "replay":
        _replay(args)
    elif args.command == "stats":
        try:
            watch(args.hours * 3600, args.every, args.data, args.out)
        except KeyboardInterrupt:
            pass
        print(json.dumps(stats_report(_read(args.out)), indent=2))
    else:
        print(json.dumps(stats_report(_read(args.file)), indent=2))


def _read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


if __name__ == "__main__":
    main()
