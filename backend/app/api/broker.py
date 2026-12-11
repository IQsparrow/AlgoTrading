"""Live broker login and status (docs/20 section 1, D81, D92).

The routes act on the live broker stack, whichever broker it is. The `/broker/flattrade/*` paths
are kept because the callback URL is registered with Flattrade; `/broker/live/*` are the
broker-neutral names.

The callback is unauthenticated because Flattrade's redirect cannot carry our token. The one-time
code is exchanged immediately and the session is kept in memory only.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_owner
from app.brokers import service as connections
from app.core.config import get_settings
from app.core.errors import AppError, ValidationError
from app.core.time import now_utc
from app.db.base import get_db
from app.db.models import User
from app.live import runtime as live_runtime
from app.live.runtime import get_runtime, live_stack

router = APIRouter(prefix="/broker", tags=["broker"])


@router.get("/live/login-url")
@router.get("/flattrade/login-url")
def login_url(
    user: User = Depends(require_owner), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Login URL of the live broker connection, or of the .env keys when none is live."""
    del user
    connections.refresh_live(db)
    stack = live_stack()
    url = stack.login_url()
    if url is None:
        raise ValidationError(
            "No broker API key. Add a broker connection and set it live, "
            "or set FLATTRADE_API_KEY in .env"
        )
    credentials = live_runtime.live_selection()[1]
    return {
        "url": url,
        "redirect_url": credentials.get("redirect_url") or None,
        "broker_id": stack.broker_id,
    }


@router.get("/live/callback")
@router.get("/flattrade/callback")
def callback(
    request_code: str | None = Query(default=None),
    code: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    connections.refresh_live(db)
    base = settings.frontend_url.rstrip("/") + "/"
    value = request_code or code
    if not value:
        return RedirectResponse(url=base + "?flattrade=missing-code", status_code=303)
    try:
        live_stack().complete_login(value)
    except AppError as exc:
        return RedirectResponse(
            url=base + "?flattrade=error&message=" + quote(exc.message), status_code=303
        )
    return RedirectResponse(url=base + "?flattrade=connected", status_code=303)


@router.get("/live/status")
@router.get("/flattrade/status")
def status(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    runtime = get_runtime()
    now = now_utc()
    feed = runtime.feed
    return {
        "broker_id": live_stack().broker_id,
        "restart_needed": live_runtime.restart_needed,
        "session": runtime.sessions.status(),
        "feed": {
            "state": feed.state,
            "last_message_at": None
            if feed.last_message_at is None
            else feed.last_message_at.isoformat(),
            "last_message_age_seconds": None
            if feed.last_message_at is None
            else round((now - feed.last_message_at).total_seconds(), 1),
            "stale": feed.is_stale(now),
            "subscriptions": feed.subscription_count(),
            "last_error": feed.last_error,
            "running": live_runtime.feed_supervised,
            "reason": live_runtime.feed_reason(feed.state, feed.is_stale(now)),
        },
        "runner": runtime.runner.status(),
        "feed_limits": {
            "stale_seconds": runtime.settings.feed_stale_seconds,
            "quote_max_age_option_seconds": runtime.settings.quote_max_age_option_seconds,
            "quote_max_age_future_seconds": runtime.settings.quote_max_age_future_seconds,
        },
    }


@router.get("/live/diagnostics")
@router.get("/flattrade/diagnostics")
def diagnostics(
    instrument_token: str = Query(min_length=1, max_length=20),
    exch: str = Query(default="NFO", max_length=8),
    user: User = Depends(require_owner),
) -> dict[str, Any]:
    """Read-only check for the real-login checklist (docs/20 section 7). Two documented market-data
    calls; the raw timestamps are returned so the time zone can be judged. Never the session."""
    del user
    now = now_utc()
    return {
        **live_stack().diagnostics(instrument_token, exch, now),
        "checked_at_utc": now.isoformat(),
    }


@router.post("/live/logout")
@router.post("/flattrade/logout")
def logout(user: User = Depends(require_owner)) -> dict[str, Any]:
    del user
    get_runtime().sessions.clear()
    return {"connected": False}
