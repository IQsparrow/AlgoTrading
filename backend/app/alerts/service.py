"""Alert service: throttled, delivered off the calling thread, and unable to raise (Q5).

`notify` is what the trading loop calls. It queues the message and returns at once; delivery runs
on a small worker pool with a timeout per send. A failing or slow channel cannot delay or break a
step, and its error is logged by channel name and safe reason only.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from app.alerts.channels import AlertChannel, AlertSendError, channels_from_settings, safe_reason
from app.core.config import get_settings
from app.core.time import now_utc

logger = logging.getLogger(__name__)

FEED_HALT: Final = "FEED_HALT"
TOKEN_EXPIRED: Final = "TOKEN_EXPIRED"
FORCE_EXIT_NO_QUOTE: Final = "FORCE_EXIT_NO_QUOTE"
KILL_SWITCH_ON: Final = "KILL_SWITCH_ON"
KILL_SWITCH_OFF: Final = "KILL_SWITCH_OFF"
DAILY_LOSS: Final = "DAILY_LOSS"
DEPLOYMENT_ERROR: Final = "DEPLOYMENT_ERROR"
DAILY_SUMMARY: Final = "DAILY_SUMMARY"
ORDERFLOW_WALL: Final = "ORDERFLOW_WALL"
ORDERFLOW_STRATEGY: Final = "ORDERFLOW_STRATEGY"
TEST: Final = "TEST"

MAX_PENDING: Final = 20  # a dead channel must not queue work without bound


@dataclass(frozen=True)
class AlertEvent:
    kind: str
    subject: str  # what the alert is about (a deployment, an account); throttling is per subject
    title: str
    body: str
    throttle_seconds: int | None = None  # None: the configured window; 0: never throttled


@dataclass(frozen=True)
class ChannelResult:
    channel: str
    ok: bool
    error: str = ""


class AlertService:
    def __init__(
        self,
        channels: list[AlertChannel],
        *,
        throttle_seconds: int = 300,
        clock: Callable[[], datetime] = now_utc,
        workers: int = 2,
    ) -> None:
        self.channels = channels
        self._throttle = throttle_seconds
        self._clock = clock
        self._last: dict[tuple[str, str], datetime] = {}
        self._lock = threading.Lock()
        self._pending = 0
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="alerts")

    @property
    def configured(self) -> bool:
        return bool(self.channels)

    @property
    def pending(self) -> int:
        """Alerts queued or being delivered."""
        with self._lock:
            return self._pending

    def allowed(self, event: AlertEvent) -> bool:
        """True, and the send is recorded, unless the same kind and subject went out recently."""
        window = self._throttle if event.throttle_seconds is None else event.throttle_seconds
        now = self._clock()
        key = (event.kind, event.subject)
        with self._lock:
            last = self._last.get(key)
            if last is not None and (now - last).total_seconds() < window:
                return False
            self._last[key] = now
            return True

    def submit(self, event: AlertEvent) -> bool:
        """Queue the alert. False when nothing is queued: no channel, throttled, or backed up."""
        if not self.channels or not self.allowed(event):
            return False
        with self._lock:
            if self._pending >= MAX_PENDING:
                logger.warning("alert dropped: %s delivery queue is full", event.kind)
                return False
            self._pending += 1
        self._pool.submit(self._deliver, event)
        return True

    def _deliver(self, event: AlertEvent) -> None:
        try:
            for result in self._send_all(event):
                if not result.ok:
                    logger.warning(
                        "alert %s failed on %s: %s", event.kind, result.channel, result.error
                    )
        finally:
            with self._lock:
                self._pending -= 1

    def _send_all(self, event: AlertEvent) -> list[ChannelResult]:
        results: list[ChannelResult] = []
        for channel in self.channels:
            try:
                channel.send(event.title, event.body)
                results.append(ChannelResult(channel.name, True))
            except AlertSendError as exc:
                results.append(ChannelResult(channel.name, False, str(exc)))
            except Exception as exc:  # a custom channel must not stop the others
                results.append(ChannelResult(channel.name, False, safe_reason(exc)))
        return results

    def send_now(self, event: AlertEvent) -> list[ChannelResult]:
        """Send on the calling thread and report each channel. For the test button only."""
        return self._send_all(event)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


_service: AlertService | None = None
_service_lock = threading.Lock()


def get_alerts() -> AlertService:
    """The process-wide service, built from the settings on first use."""
    global _service
    with _service_lock:
        if _service is None:
            settings = get_settings()
            _service = AlertService(
                channels_from_settings(settings), throttle_seconds=settings.alert_throttle_seconds
            )
        return _service


def set_alerts(service: AlertService | None) -> None:
    """Replace the process-wide service. Tests use it; None rebuilds from the settings."""
    global _service
    with _service_lock:
        if _service is not None and _service is not service:
            _service.shutdown()
        _service = service


def notify(event: AlertEvent) -> bool:
    """Queue an alert from the trading loop. Never raises, never waits on a channel."""
    try:
        return get_alerts().submit(event)
    except Exception as exc:
        logger.warning("alert %s not queued: %s", event.kind, safe_reason(exc))
        return False
