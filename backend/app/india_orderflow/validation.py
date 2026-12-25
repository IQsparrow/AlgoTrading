"""Counts what the feed really sends, to decide what may be shown (docs/indian-orderflow/09).

It never turns a tick into a trade. It only measures: does the day volume grow by exactly the last
traded quantity each time (one trade seen per update), or by more (trades were joined or skipped)?
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from app.india_orderflow.events import BookPicture, Tick

ENOUGH_STEPS = 500  # volume steps before anything is said
# A first rule, set again from a full recorded session in phase 7: with more than this share of
# volume steps holding several trades, even an estimated footprint would mislead.
MAX_JOINED_SHARE = 0.05


@dataclass
class FeedCheck:
    ticks: int = 0
    volume_steps: int = 0  # updates in which the day volume grew
    single: int = 0  # ... by exactly the last traded quantity
    joined: int = 0  # ... by more: several trades in one update, or some never shown
    odd: int = 0  # ... by less, or the volume fell
    trade_times: int = 0  # updates with a new last-trade time
    no_last_qty: int = 0  # volume steps without a last traded quantity
    books: int = 0
    levels: Counter[int] = field(default_factory=Counter)  # filled levels a side, how often
    _volume: int | None = None
    _trade_ms: int | None = None

    def tick(self, tick: Tick) -> None:
        self.ticks += 1
        if tick.exchange_ms is not None and tick.exchange_ms != self._trade_ms:
            self.trade_times += self._trade_ms is not None
            self._trade_ms = tick.exchange_ms
        if tick.day_volume is None:
            return
        if self._volume is not None and tick.day_volume != self._volume:
            growth = tick.day_volume - self._volume
            self.volume_steps += 1
            if tick.last_qty is None:
                self.no_last_qty += 1
            elif growth == tick.last_qty:
                self.single += 1
            elif growth > tick.last_qty:
                self.joined += 1
            else:
                self.odd += 1
        self._volume = tick.day_volume

    def book(self, picture: BookPicture) -> None:
        self.books += 1
        self.levels[min(len(picture.bids), len(picture.asks))] += 1

    @property
    def every_trade(self) -> str:
        """Question 1 of the feed check, as far as counting can answer it. Never
        `VERIFIED_SUPPORTED`: without a trade number a missing trade cannot be ruled out."""
        if self.volume_steps < ENOUGH_STEPS:
            return "NOT_YET_TESTED"
        unexplained = (self.joined + self.odd + self.no_last_qty) / self.volume_steps
        return "ESTIMATED_ONLY" if unexplained <= MAX_JOINED_SHARE else "NOT_SUPPORTED"

    def report(self) -> dict[str, Any]:
        return {
            "ticks": self.ticks,
            "volume_steps": self.volume_steps,
            "single": self.single,
            "joined": self.joined,
            "odd": self.odd,
            "no_last_qty": self.no_last_qty,
            "trade_times": self.trade_times,
            "books": self.books,
            "levels": {str(count): times for count, times in sorted(self.levels.items())},
            "every_trade": self.every_trade,
        }
