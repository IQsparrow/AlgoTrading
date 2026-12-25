"""The alert messages (Q5). One constructor per event so every hook words it the same way.

Messages carry no secrets: ids, rule names and exception class names only.
"""

from __future__ import annotations

from datetime import date

from app.alerts.service import (
    DAILY_LOSS,
    DAILY_SUMMARY,
    DEPLOYMENT_ERROR,
    FEED_HALT,
    FORCE_EXIT_NO_QUOTE,
    KILL_SWITCH_OFF,
    KILL_SWITCH_ON,
    ORDERFLOW_STRATEGY,
    ORDERFLOW_WALL,
    TEST,
    TOKEN_EXPIRED,
    AlertEvent,
)

DAY_SECONDS = 24 * 60 * 60


def feed_halt(reason: str) -> AlertEvent:
    return AlertEvent(
        FEED_HALT,
        "feed",
        "Feed halted: new entries blocked",
        f"{reason}. Open positions still exit.",
    )


def token_expired() -> AlertEvent:
    return AlertEvent(
        TOKEN_EXPIRED,
        "session",
        "Flattrade session missing or expired",
        "Reconnect Flattrade. New entries are blocked until the session is back.",
    )


def force_exit(deployment_id: str, symbol: str, reason: str) -> AlertEvent:
    return AlertEvent(
        FORCE_EXIT_NO_QUOTE,
        deployment_id,
        f"Forced exit queued: {symbol}",
        f"{reason}. The exit fills at the next bar's open.",
    )


def kill_switch(enabled: bool, scope: str, name: str) -> AlertEvent:
    state = "ON" if enabled else "OFF"
    effect = "new entries are blocked; exits still run" if enabled else "new entries are allowed"
    return AlertEvent(
        KILL_SWITCH_ON if enabled else KILL_SWITCH_OFF,
        scope,
        f"Kill switch {state}: {name}",
        f"Kill switch {state} for {name}: {effect}.",
    )


def daily_loss(account_name: str, account_id: str, day: date) -> AlertEvent:
    """Once per account per day: the limit stays hit until the session ends."""
    return AlertEvent(
        DAILY_LOSS,
        f"{account_id}:{day.isoformat()}",
        f"Daily loss limit hit: {account_name}",
        "The account daily loss limit is reached. No new entries today; exits still run.",
        throttle_seconds=DAY_SECONDS,
    )


def deployment_error(deployment_id: str, error_class: str) -> AlertEvent:
    return AlertEvent(
        DEPLOYMENT_ERROR,
        deployment_id,
        "Deployment error",
        f"Deployment {deployment_id} failed its live step ({error_class}). See the backend log.",
    )


def daily_summary(day: date, text: str) -> AlertEvent:
    return AlertEvent(
        DAILY_SUMMARY, day.isoformat(), f"Daily summary {day.isoformat()}", text, throttle_seconds=0
    )


def orderflow_wall(instrument_id: str, what: str, title: str, body: str) -> AlertEvent:
    """One in the throttle window for each instrument and kind of change."""
    return AlertEvent(ORDERFLOW_WALL, f"{instrument_id}:{what}", title, body)


def orderflow_strategy(version_id: str, side: str, title: str, body: str) -> AlertEvent:
    """One in the throttle window for each strategy version and side."""
    return AlertEvent(ORDERFLOW_STRATEGY, f"{version_id}:{side}", title, body)


def check_alert() -> AlertEvent:
    return AlertEvent(
        TEST,
        "test",
        "Test alert",
        "This is a test alert from Ragent.",
        throttle_seconds=0,
    )
