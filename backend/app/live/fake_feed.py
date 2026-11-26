"""Scripted socket for tests: replays recorded Flattrade frames in order (docs/20, D65 style).

When the script is exhausted, `recv` raises ConnectionError, as a closed socket would. The optional
`on_exhausted` hook lets a test stop the feed loop at that point.
"""

from __future__ import annotations

from collections.abc import Callable

from app.live.feed import FeedTransport  # noqa: F401  (documents the protocol this implements)


class FakeFeedTransport:
    def __init__(
        self,
        script: list[str | BaseException],
        *,
        on_exhausted: Callable[[], None] | None = None,
    ) -> None:
        self._script = list(script)
        self._on_exhausted = on_exhausted
        self.sent: list[str] = []
        self.connected_to: str | None = None
        self.closed = False

    async def connect(self, url: str) -> None:
        self.connected_to = url

    async def send(self, text: str) -> None:
        self.sent.append(text)

    async def recv(self) -> str:
        if not self._script:
            if self._on_exhausted is not None:
                self._on_exhausted()
            raise ConnectionError("recorded session ended")
        step = self._script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step

    async def close(self) -> None:
        self.closed = True
