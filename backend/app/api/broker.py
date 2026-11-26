"""Flattrade login and live status (docs/20 section 1, D81).

The callback is unauthenticated because Flattrade's redirect cannot carry our token. The one-time
code is exchanged immediately and the session is kept in memory only.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.errors import AppError, ValidationError
from app.core.time import now_utc
from app.db.models import User
from app.live.runtime import get_runtime

router = APIRouter(prefix="/broker/flattrade", tags=["broker"])


@router.get("/login-url")
def login_url(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    settings = get_settings()
    if not settings.flattrade_api_key:
        raise ValidationError("FLATTRADE_API_KEY is not set in .env")
    return {
        "url": f"{settings.flattrade_auth_url}?app_key={quote(settings.flattrade_api_key)}",
        "redirect_url": settings.flattrade_redirect_url or None,
    }


@router.get("/callback")
def callback(
    request_code: str | None = Query(default=None),
    code: str | None = Query(default=None),
) -> RedirectResponse:
    settings = get_settings()
    base = settings.frontend_url.rstrip("/") + "/"
    value = request_code or code
    if not value:
        return RedirectResponse(url=base + "?flattrade=missing-code", status_code=303)
    try:
        get_runtime().client.exchange_code(value)
    except AppError as exc:
        return RedirectResponse(
            url=base + "?flattrade=error&message=" + quote(exc.message), status_code=303
        )
    return RedirectResponse(url=base + "?flattrade=connected", status_code=303)


@router.get("/status")
def status(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    runtime = get_runtime()
    now = now_utc()
    feed = runtime.feed
    return {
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
            "subscriptions": len(feed.subscriptions) + len(feed.depth),
            "last_error": feed.last_error,
        },
        "runner": runtime.runner.status(),
        "feed_limits": {
            "stale_seconds": runtime.settings.feed_stale_seconds,
            "quote_max_age_option_seconds": runtime.settings.quote_max_age_option_seconds,
            "quote_max_age_future_seconds": runtime.settings.quote_max_age_future_seconds,
        },
    }


@router.get("/diagnostics")
def diagnostics(
    instrument_token: str = Query(min_length=1, max_length=20),
    exch: str = Query(default="NFO", max_length=8),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Read-only check for the real-login checklist (docs/20 section 7). Two documented market-data
    calls; the raw timestamps are returned so the time zone can be judged. Never the session."""
    del user
    client = get_runtime().client
    now = now_utc()
    quotes = client.call("GetQuotes", {"exch": exch, "token": instrument_token})
    series = client.call(
        "TPSeries",
        {
            "exch": exch,
            "token": instrument_token,
            "st": str(int((now - timedelta(hours=2)).timestamp())),
            "et": str(int(now.timestamp())),
            "intrv": "1",
        },
    )
    rows = series if isinstance(series, list) else []
    return {
        "quotes": quotes,
        "series_rows": len(rows),
        "series_first_rows": rows[:3],
        "checked_at_utc": now.isoformat(),
    }


@router.post("/logout")
def logout(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    get_runtime().sessions.clear()
    return {"connected": False}
