"""The feed supervisor keeps the current runtime's feed running (I-2F; docs/20 section 15).

The walk found the feed IDLE after login: the feed loop had never started. The status now says
why, and a runtime rebuilt after a connection change gets its feed started too.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.live import runtime as runtime_module


class _Feed:
    def __init__(self) -> None:
        self.started = 0
        self.stopped = 0
        self.state = "IDLE"

    async def run(self, stop: asyncio.Event) -> None:
        self.started += 1
        self.state = "NO_TOKEN"
        await stop.wait()
        self.stopped += 1
        self.state = "STOPPED"


def _runtime(feed: _Feed) -> SimpleNamespace:
    return SimpleNamespace(feed=feed)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(runtime_module, "FEED_RECHECK_SECONDS", 0.01)


def test_supervisor_starts_the_feed_and_stops_it(monkeypatch):
    feed = _Feed()
    monkeypatch.setattr(runtime_module, "_runtime", _runtime(feed))

    async def scenario() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(runtime_module.run_feed_supervisor(stop))
        await asyncio.sleep(0.05)
        assert feed.started == 1
        assert runtime_module.feed_supervised is True
        stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario())
    assert feed.stopped == 1
    assert runtime_module.feed_supervised is False


def test_a_rebuilt_runtime_gets_its_feed_started(monkeypatch):
    old, new = _Feed(), _Feed()
    monkeypatch.setattr(runtime_module, "_runtime", _runtime(old))

    async def scenario() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(runtime_module.run_feed_supervisor(stop))
        await asyncio.sleep(0.05)
        runtime_module._runtime = _runtime(new)  # what set_live does on a broker change
        await asyncio.sleep(0.1)
        assert old.stopped == 1
        assert new.started == 1
        stop.set()
        await asyncio.wait_for(task, timeout=2)

    asyncio.run(scenario())


def test_reason_says_the_feed_is_not_started_when_no_supervisor(monkeypatch):
    monkeypatch.setattr(runtime_module, "feed_supervised", False)
    assert "LIVE_FEED_ENABLED=true" in runtime_module.feed_reason("IDLE", True)


@pytest.mark.parametrize(
    ("state", "stale", "words"),
    [
        ("NO_TOKEN", True, "login"),
        ("BACKOFF", True, "reconnecting"),
        ("TOKEN_EXPIRED", True, "log in again"),
        ("CONNECTED", False, "Receiving ticks"),
        ("CONNECTED", True, "no ticks"),
    ],
)
def test_reason_per_state(monkeypatch, state, stale, words):
    monkeypatch.setattr(runtime_module, "feed_supervised", True)
    assert words in runtime_module.feed_reason(state, stale)
