"""Flattrade time rule (D78) and the in-memory session (D81). No database, no network."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.time import IST
from app.live.clock import flattrade_to_utc, token_expiry
from app.live.session import SessionStore


def _ist(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return IST.localize(datetime(year, month, day, hour, minute)).astimezone(UTC)


def test_text_time_is_read_as_ist_wall_clock():
    expected = datetime(2026, 11, 26, 3, 45, tzinfo=UTC)
    assert flattrade_to_utc("26-11-2026 09:15:00") == expected
    assert flattrade_to_utc("26/11/2026 09:15:00") == expected


def test_numeric_time_is_absolute_utc():
    assert flattrade_to_utc(1_800_000_000) == datetime.fromtimestamp(1_800_000_000, UTC)


def test_booleans_and_unknown_text_are_refused():
    with pytest.raises(ValueError):
        flattrade_to_utc(True)
    with pytest.raises(ValueError):
        flattrade_to_utc("yesterday")


def test_token_issued_before_five_expires_at_five_the_same_morning():
    assert token_expiry(_ist(2026, 11, 26, 4, 0)) == _ist(2026, 11, 26, 5, 0)


def test_token_issued_after_five_lasts_until_five_the_next_morning():
    assert token_expiry(_ist(2026, 11, 26, 6, 0)) == _ist(2026, 11, 27, 5, 0)


def test_late_night_token_is_capped_by_five_not_by_twenty_four_hours():
    assert token_expiry(_ist(2026, 11, 26, 23, 0)) == _ist(2026, 11, 27, 5, 0)


def test_session_hides_the_token_and_expires_at_the_cut_off():
    now = {"at": _ist(2026, 11, 26, 6, 0)}
    store = SessionStore(clock=lambda: now["at"])
    session = store.store(token="SECRET-TOKEN", client="UCC123")
    assert "SECRET" not in repr(session)
    assert "UCC123" not in repr(session)
    status = store.status()
    assert status["connected"] is True
    assert "SECRET" not in str(status)
    assert "UCC" not in str(status)
    assert store.current() is session
    now["at"] = _ist(2026, 11, 27, 5, 0)
    assert store.current() is None
    assert store.status()["connected"] is False


def test_empty_token_is_refused_and_clear_removes_the_session():
    store = SessionStore()
    with pytest.raises(ValueError):
        store.store(token="", client="C")
    store.store(token="T", client="C")
    store.clear()
    assert store.current() is None
