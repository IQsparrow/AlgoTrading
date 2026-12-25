"""Tells the owner when the entry rules of one strategy version come to hold on the live feed
(OF-1003). A message only: no order, no position. A replay never alerts."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.alerts.events import orderflow_strategy
from app.alerts.service import AlertEvent, notify
from app.core.time import to_ist
from app.data.timeframes import INTERVAL_SECONDS
from app.db.models import Strategy, StrategyVersion
from app.orderflow.alerts import KEEP, Raised, deliver
from app.orderflow.flow import SECOND
from app.orderflow.rules import Evaluation, Result, begins, refuse
from app.orderflow.types import InstrumentSpec
from app.strategies.dsl import StrategyDSL


@dataclass(frozen=True)
class Watched:
    version_id: str
    version: int
    name: str
    dsl: StrategyDSL

    @property
    def length_ms(self) -> int:
        return INTERVAL_SECONDS[self.dsl.context.timeframe] * SECOND


def watched(db: Session, version_id: str) -> Watched:
    """Raises LookupError for a version that is gone, ValidationError for one that cannot run."""
    version = db.get(StrategyVersion, version_id)
    strategy = None if version is None else db.get(Strategy, version.strategy_id)
    if version is None or strategy is None:
        raise LookupError(version_id)
    dsl = StrategyDSL.model_validate(version.dsl_json)
    refuse(dsl)
    return Watched(version.id, version.version_int, strategy.name, dsl)


class StrategyAlert:
    def __init__(self, send: Callable[[AlertEvent], bool] = notify) -> None:
        self.watched: Watched | None = None
        self.raised: deque[Raised] = deque(maxlen=KEEP)
        self.checked_ms: int | None = None  # end of the last bar that was checked
        self._send = send

    def watch(self, chosen: Watched | None) -> None:
        if chosen != self.watched:
            self.checked_ms = None
        self.watched = chosen

    def take(self, spec: InstrumentSpec, chosen: Watched, found: Evaluation, end_ms: int) -> None:
        """`found`: the bar that ended and the one before it."""
        if chosen is not self.watched:  # changed while the bar was being checked
            return
        self.checked_ms = end_ms
        for side in ("long", "short"):
            for result in begins(found.results, side):
                if result.end_ms == end_ms:
                    title, body = wording(spec, chosen, result, side)
                    alert = orderflow_strategy(chosen.version_id, side, title, body)
                    self.raised.append(deliver(self._send, alert, end_ms))


def wording(spec: InstrumentSpec, chosen: Watched, result: Result, side: str) -> tuple[str, str]:
    ended = to_ist(datetime.fromtimestamp(result.end_ms / 1000, tz=UTC))
    price = "" if result.close is None else f" at {spec.price_text(result.close)}"
    title = (
        f"{'SIMULATED ' if spec.simulated else ''}{spec.symbol}: "
        f"{side} entry rules met, {chosen.name} v{chosen.version}"
    )
    return title, (
        f"The {chosen.dsl.context.timeframe} bar that ended at {ended:%H:%M} IST closed{price}. "
        f"Checked on the {spec.symbol} perpetual, not on spot XAUUSD. "
        "These are your own rules; it is no forecast, and no order was placed."
    )
