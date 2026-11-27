"""The four questions the engine asks at each bar close, and the two built-in ways to answer.

No look-ahead: an answer for bar i may use only what was known by the close of bar i.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.strategies.dsl import StrategyDSL
from app.strategies.engine import (
    Bar,
    Values,
    entry_allowed,
    exit_met,
    short_entry_allowed,
    short_exit_met,
)

ENTER_LONG = "ENTER_LONG"
ENTER_SHORT = "ENTER_SHORT"
EXIT = "EXIT"  # closes whichever side is open
ACTIONS = (ENTER_LONG, ENTER_SHORT, EXIT)


class SignalSource(Protocol):
    def long_entry(self, i: int) -> bool: ...

    def short_entry(self, i: int) -> bool: ...

    def long_exit(self, i: int) -> bool: ...

    def short_exit(self, i: int) -> bool: ...


class RuleSignals:
    """The strategy's own entry and exit rules (the default source)."""

    def __init__(self, dsl: StrategyDSL, bars: Sequence[Bar], values: Values) -> None:
        self._dsl = dsl
        self._bars = bars
        self._values = values

    def long_entry(self, i: int) -> bool:
        return entry_allowed(self._dsl, self._bars, self._values, i)

    def short_entry(self, i: int) -> bool:
        return short_entry_allowed(self._dsl, self._bars, self._values, i)

    def long_exit(self, i: int) -> bool:
        return exit_met(self._dsl, self._values, i)

    def short_exit(self, i: int) -> bool:
        return short_exit_met(self._dsl, self._values, i)


@dataclass(frozen=True)
class QueuedSignal:
    id: str
    action: str
    at: datetime  # when the signal was received (UTC)


class QueuedSignals:
    """Signals received from outside, each placed on the bar during which it arrived.

    A signal received while bar i is forming is decided at the close of bar i and fills at the
    open of bar i+1, like a rule signal. `used` collects the signals the engine acted on or sent
    to the risk checks; the rest were not applicable at their bar.
    """

    def __init__(
        self,
        bars: Sequence[Bar],
        signals: Sequence[QueuedSignal],
        entries_allowed_at: Callable[[int], bool] = lambda i: True,
    ) -> None:
        self._entries_allowed_at = entries_allowed_at
        self._by_bar: dict[int, list[QueuedSignal]] = {}
        self.bar_of: dict[str, int] = {}
        self.too_early: list[str] = []  # received before the first bar of the series
        self.outside_session: set[str] = set()
        self.used: set[str] = set()
        starts = [bar.ts for bar in bars]
        for signal in signals:
            index = self._locate(starts, signal.at)
            if index is None:
                self.too_early.append(signal.id)
                continue
            self.bar_of[signal.id] = index
            self._by_bar.setdefault(index, []).append(signal)

    @staticmethod
    def _locate(starts: Sequence[datetime], at: datetime) -> int | None:
        """Index of the last bar that had opened by `at`."""
        found: int | None = None
        for index, start in enumerate(starts):
            if start <= at:
                found = index
            else:
                break
        return found

    def _take(self, i: int, action: str, *, entry: bool) -> bool:
        matches = [s for s in self._by_bar.get(i, []) if s.action == action]
        if not matches:
            return False
        if entry and not self._entries_allowed_at(i):
            self.outside_session.update(s.id for s in matches)
            return False
        self.used.update(s.id for s in matches)
        return True

    def long_entry(self, i: int) -> bool:
        return self._take(i, ENTER_LONG, entry=True)

    def short_entry(self, i: int) -> bool:
        return self._take(i, ENTER_SHORT, entry=True)

    def long_exit(self, i: int) -> bool:
        return self._take(i, EXIT, entry=False)

    def short_exit(self, i: int) -> bool:
        return self._take(i, EXIT, entry=False)
