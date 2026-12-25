"""The load and server measures (OF-1301): worked out by hand, and one pass over a recording."""

from __future__ import annotations

from pathlib import Path

from app.orderflow.adapters.mock import MOCK_INSTRUMENT
from app.orderflow.flow import HOUR, MINUTE
from scripts import orderflow_load as load
from tests.test_orderflow_recorder import BEGIN, Venue
from tests.test_orderflow_replay import found, record


def test_a_percentile_is_a_value_that_exists():
    values = [5.0, 1.0, 3.0, 2.0, 4.0]
    assert [load.percentile(values, s) for s in (0.2, 0.5, 0.95, 1.0)] == [1.0, 3.0, 5.0, 5.0]
    assert load.percentile([], 0.5) == 0.0


def test_the_busiest_second_and_minute_count_quiet_seconds_as_zero():
    seen = load.Arrivals()
    # 3 events in second 10, 1 in second 11, none in 12 and 13, 5 in second 14.
    at = [10_000, 10_100, 10_900, 11_500, 14_000, 14_001, 14_002, 14_003, 14_999]
    assert len(list(seen.count((t, "depth", None) for t in at))) == 9
    assert seen.total == 9 and seen.kinds["depth"] == 9
    assert seen.busiest(1) == 5
    assert seen.busiest(2) == 5  # seconds 13 and 14
    assert seen.busiest(3) == 5  # seconds 12 to 14 hold 5; seconds 10 to 12 hold 4
    assert seen.busiest(4) == 6  # seconds 11 to 14
    assert seen.busiest(60) == 9
    assert load.Arrivals().busiest(1) == 0


def test_a_pass_gives_speed_and_headroom():
    one = load.Pass(
        recorded_seconds=3600, wall_seconds=10, events=50_000, depth=40_000,
        busiest_second=250, busiest_minute=4_000, slowest_slice_ms=30, slice_p95_ms=20,
        rss_start_mb=100, rss_end_mb=110,
    )  # fmt: skip
    assert one.speed == 360
    assert one.events_per_second == 5_000
    assert one.headroom == 20


def test_memory_growth_is_read_between_the_first_and_the_last_pass():
    def made(seconds, end):
        return load.Pass(60, seconds, 600, 500, 20, 400, 5, 4, 100, end)

    out = load.replay_report([made(2.0, 150.0), made(1.0, 151.5), made(1.5, 151.9)])
    # the first pass is left out: 151.9 - 151.5
    assert out["passes"] == 3
    assert out["seconds_for_the_fastest_pass"] == 1.0
    assert out["times_real_time"] == 60
    assert out["events_per_second"] == 600
    assert out["times_the_busiest_second"] == 30
    assert out["memory_growth_between_passes_mb"] == 0.4
    assert out["memory_per_recorded_hour_mb"] is None  # a minute holds no whole hour
    hours = load.Pass(7200, 1.0, 600, 500, 20, 400, 5, 4, 100, 130, [110.0, 130.0, 150.0])
    assert load.replay_report([hours])["memory_per_recorded_hour_mb"] == 20.0
    unknown = load.Pass(60, 1.0, 600, 500, 20, 400, 5, 4, None, None)
    assert load.replay_report([unknown])["memory_growth_between_passes_mb"] is None


async def test_a_real_pass_over_a_recording_counts_what_the_replay_takes(
    session_factory, db, tmp_path
):
    venue = Venue(history=True)
    end = BEGIN + 3 * MINUTE
    await record(session_factory, tmp_path, venue, lambda c: venue.now > end)
    mine = found(db, tmp_path)
    first = load.run_pass(MOCK_INSTRUMENT, mine, BEGIN, end)
    again = load.run_pass(MOCK_INSTRUMENT, mine, BEGIN, end)
    assert first.recorded_seconds == 180
    assert first.events > 100 and first.depth > 0
    assert (first.events, first.depth, first.busiest_second) == (
        again.events,
        again.depth,
        again.busiest_second,
    )
    assert first.busiest_second >= 1 and first.busiest_minute >= first.busiest_second
    assert first.speed > 1  # faster than real time, on any machine this runs on


def test_cpu_time_is_read_from_a_line_whose_name_holds_spaces_and_a_bracket():
    line = "4321 (uv i)corn) S 1 4321 4321 0 -1 4194560 100 0 0 0 150 30 0 0 20 0 5 0 99 1 2"
    assert load.cpu_ticks(line) == 180  # 150 user + 30 system


def test_the_server_process_is_found_by_what_it_says_about_itself(tmp_path: Path):
    def make(pid: str, command: bytes, pages: int) -> None:
        folder = tmp_path / pid
        folder.mkdir()
        (folder / "cmdline").write_bytes(command)
        (folder / "statm").write_text(f"100 {pages} 10 1 0 5 0")

    make("10", b"uvicorn\0app.main:app\0--port\08000\0", 20_000)
    make("11", b"python\0-c\0from multiprocessing.spawn import spawn_main\0", 50_000)
    make("12", b"sleep\03600\0", 90_000)
    (tmp_path / "self").mkdir()  # not a number: ignored
    assert sorted(load.process_ids(tmp_path)) == [10, 11]
    assert load.memory_of(11, tmp_path) > load.memory_of(10, tmp_path)


def test_cpu_use_needs_two_samples_of_the_same_process():
    assert load.cpu_percent((7, 100, 10.0), 8, 200, 20.0) is None  # another process
    assert load.cpu_percent((7, 100, 10.0), 7, 200, 10.0) is None  # no time passed
    hertz = load.os.sysconf("SC_CLK_TCK")
    assert load.cpu_percent((7, 0, 0.0), 7, hertz * 3, 10.0) == 30.0  # 3 s of CPU in 10 s


def _line(hour: float, memory: float, **more):
    return {
        "at": int(hour * HOUR), "pid": 1, "memory_mb": memory, "cpu_percent": 2.0, "open_files": 40,
        "free_gb": 20.0, "recordings_mb": 100.0 + 30 * hour / 24, **more,
    }  # fmt: skip


def test_a_flat_server_has_no_memory_trend_and_a_growing_one_has():
    flat = [_line(h / 2, 200.0 + (50 if h < 2 else 0)) for h in range(0, 49)]  # settles after 1 h
    out = load.stats_report(flat)
    assert out["samples"] == 49 and out["hours"] == 24.0 and out["restarts"] == 0
    assert out["memory_trend_mb_per_hour_after_the_first_hour"] == 0.0
    assert out["recordings_mb_per_day"] == 30.0
    assert out["cpu_percent"]["median"] == 2.0
    growing = [_line(h / 2, 200.0 + h / 2 * 4) for h in range(0, 49)]  # 4 MB an hour
    assert load.stats_report(growing)["memory_trend_mb_per_hour_after_the_first_hour"] == 4.0


def test_a_restart_starts_a_new_stretch_and_the_trend_reads_the_longest():
    before = [_line(h, 300.0) for h in range(0, 3)]
    after = [_line(3 + h, 100.0 + 5 * h, pid=2) for h in range(0, 8)]
    out = load.stats_report(before + after)
    assert out["restarts"] == 1
    assert out["longest_stretch_hours"] == 7.0
    assert out["memory_trend_mb_per_hour_after_the_first_hour"] == 5.0
    assert load.stats_report([]) == {"samples": 0}
