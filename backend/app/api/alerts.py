"""Alerts API (Q5): which channels are on, and a test send. Secrets are never returned."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.alerts.events import check_alert
from app.alerts.service import get_alerts
from app.api.deps import get_current_user, require_owner
from app.core.config import get_settings
from app.db.models import User

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("/status")
def alert_status(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    service = get_alerts()
    settings = get_settings()
    return {
        "channels": [channel.name for channel in service.channels],
        "throttle_seconds": settings.alert_throttle_seconds,
        "daily_summary": settings.alert_daily_summary,
    }


@router.post("/test")
def send_test_alert(user: User = Depends(require_owner)) -> dict[str, Any]:
    """Send one test alert on every configured channel and report each result."""
    del user
    service = get_alerts()
    results = service.send_now(check_alert())
    return {
        "configured": service.configured,
        "results": [
            {"channel": r.channel, "ok": r.ok, "error": r.error} for r in results
        ],
    }
