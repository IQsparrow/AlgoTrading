"""The quality log: one fault, one entry, with its cause and its end (OF-203)."""

from __future__ import annotations

from app.orderflow.quality import QualityLog


def test_a_fault_is_one_entry_until_the_book_is_back():
    log = QualityLog()
    log.begin("gap", "an event is missing", 1_000, from_id=5, to_id=9)
    log.begin("disconnect", "closed", 2_000)
    log.begin("disconnect", "still closed", 3_000)
    assert [(e.kind, e.state, e.repeats) for e in log.latest(9)] == [
        ("disconnect", "open", 1),
        ("gap", "open", 0),
    ]
    log.book_restored(4_000)
    assert all((e.state, e.ended_ms) == ("repaired", 4_000) for e in log.latest(9))
    log.begin("gap", "another", 5_000)
    assert log.total == 3 and log.latest(1)[0].state == "open"


def test_a_failed_check_is_not_ended_by_the_book():
    log = QualityLog()
    log.begin("check_failed", "HTTP 500", 0)
    log.book_restored(10)
    assert log.latest(1)[0].state == "open"
    log.end("check_failed", 20)
    assert log.latest(1)[0].ended_ms == 20


def test_lost_trades_stay_lost_and_the_log_is_bounded():
    log = QualityLog(keep=2)
    for i in range(3):
        log.note("trades_missing", "1 trade", i, i, state="lost", from_id=i, to_id=i + 2)
    log.book_restored(9)
    assert [e.number for e in log.latest(9)] == [3, 2] and log.total == 3
    assert {e.state for e in log.events} == {"lost"}
