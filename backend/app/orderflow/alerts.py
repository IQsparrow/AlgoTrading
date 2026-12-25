"""Alerts about liquidity walls of the live feed, through the app's alert service (OF-903).

A replay never alerts. The rules belong to the owner and are one `system_controls` row.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, get_args

from app.alerts.events import orderflow_wall
from app.alerts.service import AlertEvent, get_alerts, notify
from app.orderflow.types import InstrumentSpec
from app.orderflow.walls import REACH, Kind, WallEvent

AlertKind = Literal["created", "withdrawn", "reduced", "replenished", "migrated"]
KINDS: dict[Kind, AlertKind] = {
    Kind.CREATED: "created",
    Kind.WITHDRAWN: "withdrawn",
    Kind.REDUCED: "reduced",
    Kind.REPLENISHED: "replenished",
    Kind.MIGRATED: "migrated",
}
NOTE = "Counted from the public order book. It does not show who placed an order or why it went."
KEEP = 50

Delivery = Literal["sent", "held_back", "no_channel"]


@dataclass(frozen=True)
class Rules:
    on: bool = False
    kinds: tuple[AlertKind, ...] = ("created", "withdrawn")
    min_score: int = 60
    max_ticks: int = REACH  # from the mid

    def text(self) -> str:
        return f"{int(self.on)}:{self.min_score}:{self.max_ticks}:{','.join(self.kinds)}"

    @classmethod
    def read(cls, text: str) -> Rules:
        """A row that cannot be read means the defaults, which are off."""
        try:
            on, score, ticks, kinds = text.split(":")
            chosen = tuple(k for k in get_args(AlertKind) if k in kinds.split(","))
            return cls(on == "1", chosen, int(score), int(ticks))
        except ValueError:
            return cls()

    def match(self, event: WallEvent) -> bool:
        if not self.on or KINDS.get(event.kind) not in self.kinds:
            return False
        if event.kind is Kind.CREATED and not event.since_known:
            return False  # it stood there before the feed began, so it is no news
        return event.score >= self.min_score and event.distance <= self.max_ticks


@dataclass(frozen=True)
class Raised:
    at_ms: int
    title: str
    body: str
    delivery: Delivery


class WallAlerts:
    def __init__(self, send: Callable[[AlertEvent], bool] = notify) -> None:
        self.rules = Rules()
        self.raised: deque[Raised] = deque(maxlen=KEEP)
        self._send = send

    def take(self, spec: InstrumentSpec, event: WallEvent) -> None:
        """Runs on the feed's loop: it only puts the message in the alert service's queue."""
        if not self.rules.match(event):
            return
        title, body = wording(spec, event)
        alert = orderflow_wall(spec.instrument_id, KINDS[event.kind], title, body)
        self.raised.append(deliver(self._send, alert, event.at_ms))


def deliver(send: Callable[[AlertEvent], bool], alert: AlertEvent, at_ms: int) -> Raised:
    delivery: Delivery = (
        "sent" if send(alert) else "held_back" if get_alerts().configured else "no_channel"
    )
    return Raised(at_ms, alert.title, alert.body, delivery)


def wording(spec: InstrumentSpec, event: WallEvent) -> tuple[str, str]:
    """What was measured, in plain words, and nothing about who or why."""

    def qty(steps: int) -> str:
        return f"{spec.qty_text(steps)} {spec.base_asset}"

    change, price = event.changes, spec.price_text(event.price)
    side = "Buy wall" if event.side == "BID" else "Sell wall"
    now = f"{qty(event.qty)} rests at {price} now"
    if event.kind is Kind.MIGRATED and event.from_price is not None:
        what = "moved"
        text = f"One like it was withdrawn at {spec.price_text(event.from_price)} just before"
    elif event.kind is Kind.CREATED:
        what, text = "appeared", "It is larger than 99% of the levels around it"
    elif event.kind is Kind.REPLENISHED:
        what = "refilled"
        text = f"{qty(change.replenished)} came back after trades took some of it"
    else:
        what = "withdrawn" if event.kind is Kind.WITHDRAWN else "reduced"
        text = (
            f"It fell from {qty(event.before)}: {qty(change.traded)} traded, "
            f"{qty(change.withdrawn)} left without a trade"
        )
        if change.unexplained:
            text += f", {qty(change.unexplained)} is not explained because data is missing"
    title = f"{'SIMULATED ' if spec.simulated else ''}{spec.symbol}: {side.lower()} {what}, {price}"
    return title, f"{now}. {text}. Score {event.score} of 100. {NOTE}"
