"""What went wrong with the feed, when, and whether it was repaired. Kept in memory (the last 500).

One fault is one entry. While it lasts, a repeat of the same fault (a second failed reconnect)
raises its `repeats` instead of adding a line. States: `open`, `repaired`, and `lost` for trades
that never arrived. Those turn to `repaired` when the venue's history still had them.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

MAX_EVENTS = 500
# Faults that take the book away; they end when a proven book is back.
BOOK_FAULTS = frozenset(
    {"gap", "crossed", "out_of_range", "buffer", "invalid", "disconnect", "rate_limited", "failed"}
)


@dataclass
class QualityEvent:
    number: int
    kind: str
    detail: str
    started_ms: int
    ended_ms: int | None = None
    state: str = "open"
    from_id: int | None = None  # last id held before the hole
    to_id: int | None = None  # first id after it
    repeats: int = 0


class QualityLog:
    def __init__(self, keep: int = MAX_EVENTS) -> None:
        self.events: deque[QualityEvent] = deque(maxlen=keep)
        self.total = 0
        self._open: dict[str, QualityEvent] = {}

    def _add(self, event: QualityEvent) -> None:
        self.total += 1
        event.number = self.total
        self.events.append(event)

    def begin(
        self,
        kind: str,
        detail: str,
        now_ms: int,
        from_id: int | None = None,
        to_id: int | None = None,
    ) -> None:
        running = self._open.get(kind)
        if running is not None:
            running.repeats += 1
            running.detail = detail
            return
        event = QualityEvent(0, kind, detail, now_ms, from_id=from_id, to_id=to_id)
        self._open[kind] = event
        self._add(event)

    def end(self, kind: str, now_ms: int) -> None:
        event = self._open.pop(kind, None)
        if event is not None:
            event.ended_ms, event.state = now_ms, "repaired"

    def book_restored(self, now_ms: int) -> None:
        for kind in BOOK_FAULTS & self._open.keys():
            self.end(kind, now_ms)

    def note(
        self,
        kind: str,
        detail: str,
        started_ms: int,
        ended_ms: int,
        *,
        state: str = "repaired",
        from_id: int | None = None,
        to_id: int | None = None,
    ) -> None:
        """A fault that is already over when it is noticed."""
        self._add(QualityEvent(0, kind, detail, started_ms, ended_ms, state, from_id, to_id))

    def found(self, from_id: int, to_id: int, detail: str) -> None:
        """The trades between the two numbers were fetched after all."""
        for event in reversed(self.events):
            if (event.kind, event.from_id, event.to_id) == ("trades_missing", from_id, to_id):
                event.state, event.detail = "repaired", detail
                return

    def latest(self, count: int) -> list[QualityEvent]:
        return list(self.events)[-count:][::-1]
