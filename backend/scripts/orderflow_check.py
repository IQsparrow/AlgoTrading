"""Watch the OrderFlow feed for a while and write down how it behaved. Public data, no login.

    python -m scripts.orderflow_check --minutes 10
    python -m scripts.orderflow_check --hours 24 --out /data/check.jsonl
    python -m scripts.orderflow_check --report /data/check.jsonl

It runs its own collector, apart from the app. Each line is one sample or one fault; no price and no
trade is stored. Stop it with Ctrl+C at any time: the report covers what was written.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from app.orderflow.collector import Collector, now_ms
from app.orderflow.service import ADAPTERS

KEPT = (
    "last_event_age_ms latency_ms_p50 latency_ms_p95 messages bytes_received updates_applied"
    " sequence_gaps crossed_books snapshots reconnects invalid_messages book_checks book_mismatches"
).split()


def memory_mb() -> float | None:
    """Memory in use now, where the system says (Linux); elsewhere unknown rather than a guess."""
    try:
        pages = int(Path("/proc/self/statm").read_text().split()[1])
    except OSError:
        return None
    return round(pages * 4096 / 1e6, 1)


def sample(collector: Collector, cpu_percent: float) -> dict[str, Any]:
    view = collector.view(1)
    flow = view["flow"] or {}
    held = (view["book"] or {}).get("levels_held")
    return {
        "at": now_ms(),
        "status": view["status"],
        **{key: view["health"][key] for key in KEPT},
        "trades": flow.get("trades", 0),
        "missing_trades": flow.get("missing_trades", 0),
        "interruptions": flow.get("interruptions", 0),  # times trades may have been missed
        "levels_held": held,
        "cpu_percent": cpu_percent,
        "memory_mb": memory_mb(),
    }


def report(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """What the samples and faults add up to."""
    samples = [line for line in lines if "status" in line]
    # A fault is written when it begins and again when it ends; the last line of each counts.
    faults = {line["fault"]["number"]: line["fault"] for line in lines if "fault" in line}
    if len(samples) < 2:
        return {"samples": len(samples), "note": "too few samples for a report"}
    first, last = samples[0], samples[-1]
    hours = (last["at"] - first["at"]) / 3_600_000
    steps = [b["at"] - a["at"] for a, b in zip(samples, samples[1:], strict=False)]
    usual = sorted(steps)[len(steps) // 2]
    slowest = [s["latency_ms_p95"] for s in samples if s["latency_ms_p95"] is not None]
    memory = [s["memory_mb"] for s in samples if s["memory_mb"] is not None]
    after_first_hour = [
        s["memory_mb"]
        for s in samples
        if s["memory_mb"] is not None and s["at"] - first["at"] >= 3_600_000
    ]
    return {
        "samples": len(samples),
        "hours": round(hours, 2),
        "status_percent": {
            status: round(100 * count / len(samples), 2)
            for status, count in Counter(s["status"] for s in samples).items()
        },
        # Nothing was sampled for much longer than usual: the computer slept or the program hung.
        "pauses": sum(1 for step in steps if step > 3 * usual),
        "longest_pause_seconds": round(max(steps) / 1000),
        "faults": dict(Counter(f["kind"] for f in faults.values())),
        "faults_not_repaired": sorted(f["number"] for f in faults.values() if f["state"] == "open"),
        "longest_fault_seconds": max((f["seconds"] for f in faults.values()), default=0),
        "book_checks": last["book_checks"],
        "book_mismatches": last["book_mismatches"],
        "updates": last["updates_applied"],
        "trades": last["trades"],
        "missing_trades": last["missing_trades"],
        "interruptions": last["interruptions"],
        "megabytes_a_day": round(
            (last["bytes_received"] - first["bytes_received"]) / 1e6 / hours * 24, 1
        )
        if hours
        else None,
        "worst_latency_ms_p95": max(slowest, default=None),
        "highest_cpu_percent": max(s["cpu_percent"] for s in samples),
        "memory_mb": {
            "first": memory[0] if memory else None,
            "after_one_hour": after_first_hour[0] if after_first_hour else None,
            "last": memory[-1] if memory else None,
            "highest": max(memory, default=None),
        },
    }


async def watch(source: str, symbol: str | None, seconds: float, every: float, out: Any) -> None:
    collector = Collector(ADAPTERS[source](), symbol=symbol)
    task = asyncio.create_task(collector.run())
    started, cpu, at = time.monotonic(), time.process_time(), time.monotonic()
    written: dict[int, str] = {}

    def write(line: dict[str, Any]) -> None:
        out.write(json.dumps(line) + "\n")
        out.flush()

    try:
        while time.monotonic() - started < seconds:
            await asyncio.sleep(every)
            used, now = time.process_time(), time.monotonic()
            write(sample(collector, round(100 * (used - cpu) / (now - at), 2)))
            cpu, at = used, now
            for fault in reversed(collector.view(1)["quality"]):
                if written.get(fault["number"]) != fault["state"]:
                    written[fault["number"]] = fault["state"]
                    write({"fault": fault})
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Watch the OrderFlow feed and report on it.")
    parser.add_argument("--hours", type=float, default=0)
    parser.add_argument("--minutes", type=float, default=0)
    parser.add_argument("--every", type=float, default=60, help="seconds between samples")
    parser.add_argument("--source", choices=sorted(ADAPTERS), default="binance")
    parser.add_argument("--symbol")
    parser.add_argument("--out", type=Path, default=Path("orderflow_check.jsonl"))
    parser.add_argument("--report", type=Path, help="only print the report of an earlier run")
    args = parser.parse_args()
    path = args.report or args.out
    if args.report is None:
        seconds = args.hours * 3600 + args.minutes * 60 or 600
        if path.exists():
            sys.exit(f"{path} exists already; choose another --out")
        with path.open("w") as out:
            try:
                asyncio.run(watch(args.source, args.symbol, seconds, args.every, out))
            except KeyboardInterrupt:
                pass
    lines = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    print(json.dumps(report(lines), indent=2))


if __name__ == "__main__":
    main()
