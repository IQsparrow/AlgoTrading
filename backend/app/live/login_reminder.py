"""Daily Telegram reminder for the owner's Flattrade browser login (I-2).

The owner logs in by hand. This module sends only fixed text and an optional public app link;
it never contains a token, a secret or the redirect query string.
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from app.alerts.service import AlertEvent, get_alerts
from app.core.config import Settings
from app.core.sessions import is_trading_day
from app.core.time import now_utc, to_ist

SLOTS = ("08:45", "09:10", "09:30")


def slot_due(local: datetime, slot: str) -> bool:
    hour, minute = (int(v) for v in slot.split(":"))
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return local >= target


async def run_login_reminder(stop: asyncio.Event, settings: Settings) -> None:
    sent: set[tuple[str, str]] = set()
    connected_sent: set[str] = set()
    if not settings.login_reminder_enabled:
        return
    while not stop.is_set():
        now = now_utc()
        local = to_ist(now)
        day = local.date().isoformat()
        if is_trading_day(local.date()):
            try:
                from app.live.runtime import get_runtime

                status = get_runtime().sessions.status()
                connected = bool(status.get("connected"))
            except Exception:
                connected = False
            if connected:
                if day not in connected_sent:
                    get_alerts().submit(
                        AlertEvent(
                            kind="FLATTRADE_CONNECTED",
                            subject="flattrade",
                            title="Flattrade connected",
                            body="The daily Flattrade login is connected.",
                            throttle_seconds=0,
                        )
                    )
                    connected_sent.add(day)
            else:
                slots = SLOTS
                configured = settings.login_reminder_at_ist
                if configured and configured not in slots:
                    slots = (configured, "09:10", "09:30")
                for slot in slots:
                    key = (day, slot)
                    if key in sent or not slot_due(local, slot):
                        continue
                    link = settings.public_app_url.rstrip("/") if settings.public_app_url else ""
                    tail = (
                        f"{link}/#/connections"
                        if link
                        else "open the Connections screen"
                    )
                    get_alerts().submit(
                        AlertEvent(
                            kind="FLATTRADE_LOGIN_NEEDED",
                            subject="flattrade",
                            title="Flattrade login needed for today",
                            body=tail,
                            throttle_seconds=0,
                        )
                    )
                    sent.add(key)
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
        except TimeoutError:
            pass
