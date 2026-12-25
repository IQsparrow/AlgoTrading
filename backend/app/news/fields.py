"""The one place that checks what an event says, for hand entry and for file import alike.

Everything that comes in is text written by someone else: it is length-limited, stripped of control
characters and stored as plain text. Money-like values are Decimal, never float.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

from app.core.errors import ValidationError

CATEGORIES = (
    "scheduled_event",
    "economic_release",
    "rate_decision",
    "cb_speech",
    "policy_statement",
    "earnings",
    "guidance",
    "corporate_action",
    "exchange_notice",
    "regulatory",
    "government",
    "budget",
    "geopolitics",
    "commodity_supply",
    "breaking",
)
STATUSES = ("scheduled", "released", "reported", "official", "unverified", "cancelled")
IMPORTANCES = ("low", "medium", "high")
VALUE_FIELDS = ("actual", "consensus", "previous")
FIELDS = (
    "title",
    "summary",
    "category",
    "status",
    "importance",
    "country",
    "currency",
    "scheduled_at",
    "occurred_at",
    "actual",
    "consensus",
    "previous",
    "unit",
    "source_name",
    "source_url",
)

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_NUMBER = re.compile(r"[+-]?\d{1,20}(\.\d{1,8})?")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _text(raw: Mapping[str, Any], name: str, limit: int, *, one_line: bool = True) -> str:
    value = raw.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be text")
    cleaned = _CONTROL.sub("", value).strip()
    if one_line:
        cleaned = " ".join(cleaned.split())
    if len(cleaned) > limit:
        raise ValidationError(f"{name} is longer than {limit} characters")
    return cleaned


def _choice(raw: Mapping[str, Any], name: str, allowed: tuple[str, ...], default: str) -> str:
    value = _text(raw, name, 40).lower() or default
    if value not in allowed:
        raise ValidationError(f"{name} must be one of: {', '.join(allowed)}")
    return value


def _code(raw: Mapping[str, Any], name: str, length: int) -> str:
    value = _text(raw, name, 40).upper()
    if value and not re.fullmatch(f"[A-Z]{{{length}}}", value):
        raise ValidationError(f"{name} must be a {length}-letter code")
    return value


def moment(value: str, name: str) -> tuple[datetime, bool]:
    """A date (`2026-12-05`), or a date and time with its zone. Returns UTC and whether only the
    date is known; a date is kept as 00:00 UTC of that day and never shifted by a zone."""
    try:
        if _DATE.fullmatch(value):
            return datetime.combine(date.fromisoformat(value), time(), UTC), True
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"{name} is not a date or a time: {value[:40]}") from None
    if parsed.tzinfo is None:
        raise ValidationError(f"{name} has no time zone: add +05:30 (IST) or Z (UTC)")
    if not 1990 <= parsed.year <= 2100:
        raise ValidationError(f"{name} is outside 1990 to 2100")
    return parsed.astimezone(UTC), False


def _number(raw: Mapping[str, Any], name: str) -> Decimal | None:
    value = raw.get(name)
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    # A JSON number arrives as int or Decimal; a float would already have lost digits.
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise ValidationError(f"{name} must be a number")
    text = str(value).strip()
    if not _NUMBER.fullmatch(text):
        raise ValidationError(
            f"{name} must be a plain number (no %, commas or words; at most 8 decimals)"
        )
    try:
        return Decimal(text)
    except InvalidOperation:  # pragma: no cover - the pattern already excludes it
        raise ValidationError(f"{name} must be a number") from None


def _link(raw: Mapping[str, Any]) -> str:
    value = _text(raw, "source_url", 500)
    if not value:
        return ""
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or " " in value:
        raise ValidationError("source_url must be a web address starting with http:// or https://")
    return value


def clean_fields(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The stored columns of one event version, or a ValidationError saying what is wrong."""
    title = _text(raw, "title", 200)
    if not title:
        raise ValidationError("title is required")
    out: dict[str, Any] = {
        "title": title,
        "summary": _text(raw, "summary", 2000, one_line=False),
        "category": _choice(raw, "category", CATEGORIES, ""),
        "importance": _choice(raw, "importance", IMPORTANCES, "medium"),
        "status": _choice(raw, "status", STATUSES, "scheduled"),
        "country": _code(raw, "country", 2),
        "currency": _code(raw, "currency", 3),
        "unit": _text(raw, "unit", 16),
        "source_name": _text(raw, "source_name", 80),
        "source_url": _link(raw),
    }
    for name in ("scheduled_at", "occurred_at"):
        text = _text(raw, name, 40)
        at, date_only = moment(text, name) if text else (None, False)
        out[name] = at
        out[name.replace("_at", "_date_only")] = date_only
    out["event_at"] = out["occurred_at"] or out["scheduled_at"]
    if out["event_at"] is None:
        raise ValidationError("give scheduled_at or occurred_at")
    for name in VALUE_FIELDS:
        out[name] = _number(raw, name)
    return out
