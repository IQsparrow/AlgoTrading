"""The long-run watcher: what its report adds up to, and a short run on the mock."""

from __future__ import annotations

import io
import json

from scripts.orderflow_check import report, watch


def _sample(minute: int, status: str = "VALID", **values) -> dict:
    base = {
        "at": minute * 60_000,
        "status": status,
        "latency_ms_p95": 100,
        "bytes_received": minute * 1_000_000,
        "updates_applied": minute,
        "trades": minute,
        "missing_trades": 0,
        "interruptions": 0,
        "book_checks": 1,
        "book_mismatches": 0,
        "cpu_percent": 1.0,
        "memory_mb": 70.0,
    }
    return {**base, **values}


def _fault(number: int, kind: str, state: str, seconds: float) -> dict:
    return {"fault": {"number": number, "kind": kind, "state": state, "seconds": seconds}}


def test_the_report_counts_time_faults_and_volume():
    lines = [
        _sample(0),
        _sample(1, "DISCONNECTED", latency_ms_p95=900),
        _fault(1, "disconnect", "open", 20),
        _sample(2),
        _fault(1, "disconnect", "repaired", 45),
        _fault(2, "gap", "open", 5),
        _sample(3, memory_mb=75.0),
        _sample(60, memory_mb=80.0),  # nothing for 57 minutes: the computer slept
    ]
    result = report(lines)
    assert result["hours"] == 1 and result["status_percent"] == {
        "VALID": 80.0,
        "DISCONNECTED": 20.0,
    }
    assert result["faults"] == {"disconnect": 1, "gap": 1}
    assert result["faults_not_repaired"] == [2] and result["longest_fault_seconds"] == 45
    assert (result["pauses"], result["longest_pause_seconds"]) == (1, 57 * 60)
    assert result["megabytes_a_day"] == 60 * 24
    assert result["worst_latency_ms_p95"] == 900
    assert result["memory_mb"] == {
        "first": 70.0,
        "after_one_hour": 80.0,
        "last": 80.0,
        "highest": 80.0,
    }


def test_too_few_samples_make_no_claim():
    assert "too few" in report([_sample(0)])["note"]


async def test_a_short_run_writes_samples_and_no_prices():
    out = io.StringIO()
    await watch("mock", None, seconds=0.6, every=0.2, out=out)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(lines) >= 2 and lines[-1]["status"] == "VALID"
    assert not {"book", "price", "best_bid"} & lines[-1].keys()
