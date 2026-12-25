"""The order book at the end of each minute, in the few figures a rule may ask for (OF-1003).

A rule is checked when a bar ends, and every bar ends with a minute. Only this makes the book's
part of a past check repeatable: the book itself moves on.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from app.orderflow.flow import MINUTE, SECOND
from app.orderflow.heatmap import Column, Sample
from app.orderflow.walls import Side, Wall

LEVELS = (5, 10, 20)
KEEP = 1_500  # minutes, a little over a day


@dataclass(frozen=True, slots=True)
class Standing:
    side: Side
    price: int
    qty: int
    score: int
    seconds: int


@dataclass(frozen=True, slots=True)
class Mark:
    at_ms: int  # the end of the minute
    seconds: int  # seconds of it in which the proven book was seen
    bid: int
    ask: int
    imbalance: dict[int, Decimal | None]  # by the number of best prices
    walls: tuple[Standing, ...]


class Marks:
    def __init__(self) -> None:
        self.kept: deque[Mark] = deque(maxlen=KEEP)
        self._minute = 0
        self._seconds = 0

    def take(self, column: Column, walls: Iterable[Wall]) -> None:
        """One second of the proven book, after the walls have read it. A minute whose last second
        is not proven gets no mark."""
        end = column.start_ms + SECOND
        minute = column.start_ms // MINUTE
        if minute != self._minute:
            self._minute, self._seconds = minute, 0
        self._seconds += 1
        if end % MINUTE:
            return
        sample = column.sample
        standing = (
            Standing(w.side, w.price, w.qty, w.score.total, w.above_ms // SECOND) for w in walls
        )
        self.kept.append(
            Mark(
                at_ms=end,
                seconds=self._seconds,
                bid=sample.bid,
                ask=sample.ask,
                imbalance={n: imbalance(sample, n) for n in LEVELS},
                walls=tuple(standing),
            )
        )


def imbalance(sample: Sample, levels: int) -> Decimal | None:
    """As `dom.imbalance`: (bids - asks) / (bids + asks) over the best `levels` prices of each
    side. None when the proven range does not hold that many."""
    bids = sample.cells[: sample.bid - sample.low + 1]
    asks = sample.cells[sample.ask - sample.low :]
    best_bids, best_asks = bids[bids > 0][-levels:], asks[asks > 0][:levels]
    if len(best_bids) < levels or len(best_asks) < levels:
        return None
    bid, ask = int(best_bids.sum(dtype=np.uint64)), int(best_asks.sum(dtype=np.uint64))
    return (Decimal(bid - ask) / Decimal(bid + ask)).quantize(Decimal("0.01"), ROUND_HALF_UP)
