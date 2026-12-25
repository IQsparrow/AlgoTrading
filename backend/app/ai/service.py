"""AI connections, the call log and the monthly budget (D94).

`run` is the only way the app calls a provider: it checks the budget, makes one request, and
records the call. The prompt and the answer are never stored or logged.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import registry
from app.ai.contract import (
    AIBudgetExceeded,
    AIMessage,
    AINotConfigured,
    AIProviderError,
    AIRequest,
    AIResponse,
    Credentials,
    Effort,
)
from app.brokers import crypto
from app.core.config import get_settings
from app.core.errors import NotFoundError, ValidationError
from app.core.time import now_utc
from app.db.models import AICall, AIConnection, User

DEFAULT_MONTHLY_TOKENS = 2_000_000
MAX_MONTHLY_TOKENS = 500_000_000
USE_CASES = ("strategy_draft", "explain_backtest", "telegram_parse", "orderflow_analysis")
CONFIG_KEYS = ("monthly_token_budget", *(f"model_{name}" for name in USE_CASES))


MAX_SETTING_LENGTH = 200


def _setting_names(provider_id: str) -> tuple[str, ...]:
    """A provider's own non-secret fields (for example a base URL or a region). They travel in
    `config` beside the budget and model settings and are returned by the API; a provider must
    not name a field like one of `CONFIG_KEYS`."""
    names = registry.get(provider_id).descriptor.field_names(secret=False)
    return tuple(n for n in names if n not in CONFIG_KEYS)


def _provider_settings(provider_id: str, config: dict[str, Any]) -> dict[str, str]:
    """The provider's non-secret values held in a stored or submitted config."""
    return {
        name: str(config[name])
        for name in _setting_names(provider_id)
        if config.get(name) not in (None, "")
    }


def _clean_config(provider_id: str, config: dict[str, Any]) -> dict[str, Any]:
    descriptor = registry.get(provider_id).descriptor
    settings = {
        spec.name: spec for spec in descriptor.fields if spec.name in _setting_names(provider_id)
    }
    unknown = sorted(set(config) - set(CONFIG_KEYS) - set(settings))
    if unknown:
        raise ValidationError(f"unknown setting(s): {', '.join(unknown)}", {"fields": unknown})
    models = {m.id for m in descriptor.models}
    out: dict[str, Any] = {}
    for key, value in config.items():
        if value in (None, ""):
            continue
        if key in settings:
            spec = settings[key]
            if not isinstance(value, str):
                raise ValidationError(f"{spec.label} must be text")
            text = value.strip()
            if len(text) > MAX_SETTING_LENGTH:
                raise ValidationError(f"{spec.label} is too long (max {MAX_SETTING_LENGTH})")
            if spec.choices and text not in spec.choices:
                raise ValidationError(f"{spec.label} must be one of: {', '.join(spec.choices)}")
            if text:
                out[key] = text
        elif key == "monthly_token_budget":
            try:
                budget = int(value)
            except (TypeError, ValueError):
                raise ValidationError("monthly_token_budget must be a whole number") from None
            if not 0 <= budget <= MAX_MONTHLY_TOKENS:
                raise ValidationError(
                    f"monthly_token_budget must be between 0 and {MAX_MONTHLY_TOKENS}"
                )
            out[key] = budget
        else:
            if value not in models:
                raise ValidationError(f"{key}: unknown model {value}", {"models": sorted(models)})
            out[key] = value
    return out


def _check_provider(provider_id: str, secrets: dict[str, str], config: dict[str, Any]) -> None:
    provider = registry.get(provider_id)
    problems = provider.validate(
        Credentials(secrets=secrets, config=_provider_settings(provider_id, config))
    )
    if problems:
        raise ValidationError("; ".join(problems), {"problems": problems})


def _label(db: Session, user: User, label: str, exclude_id: str | None = None) -> str:
    clean = label.strip()
    if not clean or len(clean) > 64:
        raise ValidationError("label must be 1 to 64 characters")
    clash = db.scalar(
        select(AIConnection).where(AIConnection.user_id == user.id, AIConnection.label == clean)
    )
    if clash is not None and clash.id != exclude_id:
        raise ValidationError(f"you already have an AI connection named {clean}")
    return clean


def credentials_of(connection: AIConnection) -> Credentials:
    return Credentials(
        secrets=crypto.decrypt(get_settings(), connection.secrets_encrypted),
        config=_provider_settings(connection.provider_id, dict(connection.config or {})),
    )


def list_connections(db: Session, user: User) -> list[AIConnection]:
    return list(
        db.scalars(
            select(AIConnection)
            .where(AIConnection.user_id == user.id)
            .order_by(AIConnection.created_at)
        )
    )


def get_connection(db: Session, user: User, connection_id: str) -> AIConnection:
    connection = db.get(AIConnection, connection_id)
    if connection is None or connection.user_id != user.id:
        raise NotFoundError("AI connection not found")
    return connection


def to_public(connection: AIConnection) -> dict[str, Any]:
    descriptor = registry.get(connection.provider_id).descriptor
    try:
        stored = set(crypto.decrypt(get_settings(), connection.secrets_encrypted))
        readable = True
    except crypto.CredentialsUnreadable:
        stored, readable = set(), False
    return {
        "id": connection.id,
        "provider_id": connection.provider_id,
        "provider_name": descriptor.name,
        "label": connection.label,
        "config": dict(connection.config or {}),
        "secrets_set": sorted(n for n in descriptor.field_names(secret=True) if n in stored),
        "secrets_readable": readable,
        "is_default": connection.is_default,
        "created_at": connection.created_at.isoformat(),
    }


def create_connection(
    db: Session,
    user: User,
    *,
    provider_id: str,
    label: str,
    secrets: dict[str, str],
    config: dict[str, Any],
) -> AIConnection:
    provider = registry.get(provider_id)
    allowed = set(provider.descriptor.field_names(secret=True))
    unknown = sorted(set(secrets) - allowed)
    if unknown:
        raise ValidationError(f"unknown field(s): {', '.join(unknown)}", {"fields": unknown})
    clean = {k: v.strip() for k, v in secrets.items() if v and v.strip()}
    clean_config = _clean_config(provider_id, config)
    _check_provider(provider_id, clean, clean_config)
    connection = AIConnection(
        user_id=user.id,
        provider_id=provider_id,
        label=_label(db, user, label),
        secrets_encrypted=crypto.encrypt(get_settings(), clean),
        config=clean_config,
        is_default=not list_connections(db, user),  # the first one becomes the default
    )
    db.add(connection)
    db.commit()
    db.refresh(connection)
    return connection


def update_connection(
    db: Session,
    user: User,
    connection_id: str,
    *,
    label: str | None = None,
    secrets: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    is_default: bool | None = None,
) -> AIConnection:
    """A secret left out keeps its stored value. `config` replaces the stored settings."""
    connection = get_connection(db, user, connection_id)
    provider = registry.get(connection.provider_id)
    if label is not None:
        connection.label = _label(db, user, label, connection.id)
    if secrets:
        allowed = set(provider.descriptor.field_names(secret=True))
        unknown = sorted(set(secrets) - allowed)
        if unknown:
            raise ValidationError(f"unknown field(s): {', '.join(unknown)}", {"fields": unknown})
        merged = {
            **credentials_of(connection).secrets,
            **{k: v.strip() for k, v in secrets.items() if v and v.strip()},
        }
        connection.secrets_encrypted = crypto.encrypt(get_settings(), merged)
    if config is not None:
        clean_config = _clean_config(connection.provider_id, config)
        if _setting_names(connection.provider_id):
            # A required non-secret setting cannot be dropped by an update.
            stored = dict(credentials_of(connection).secrets)
            _check_provider(connection.provider_id, stored, clean_config)
        connection.config = clean_config
    if is_default:
        for other in list_connections(db, user):
            other.is_default = other.id == connection.id
    connection.updated_at = now_utc()
    db.commit()
    db.refresh(connection)
    return connection


def delete_connection(db: Session, user: User, connection_id: str) -> None:
    connection = get_connection(db, user, connection_id)
    was_default = connection.is_default
    db.delete(connection)
    db.commit()
    remaining = list_connections(db, user)
    if was_default and remaining:
        remaining[0].is_default = True
        db.commit()


def default_connection(db: Session, user: User) -> AIConnection:
    connections = list_connections(db, user)
    if not connections:
        raise AINotConfigured()
    return next((c for c in connections if c.is_default), connections[0])


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage(db: Session, user: User, now: datetime | None = None) -> dict[str, Any]:
    """Tokens used this calendar month (UTC) and the budget of the default connection."""
    now = now or now_utc()
    row = db.execute(
        select(
            func.coalesce(func.sum(AICall.input_tokens), 0),
            func.coalesce(func.sum(AICall.output_tokens), 0),
            func.count(AICall.id),
        ).where(AICall.user_id == user.id, AICall.created_at >= month_start(now))
    ).one()
    connections = list_connections(db, user)
    budget = DEFAULT_MONTHLY_TOKENS
    if connections:
        chosen = next((c for c in connections if c.is_default), connections[0])
        budget = int((chosen.config or {}).get("monthly_token_budget", DEFAULT_MONTHLY_TOKENS))
    used = int(row[0]) + int(row[1])
    return {
        "month_start": month_start(now).isoformat(),
        "input_tokens": int(row[0]),
        "output_tokens": int(row[1]),
        "calls": int(row[2]),
        "used_tokens": used,
        "budget_tokens": budget,
        "remaining_tokens": max(0, budget - used),
        "configured": bool(connections),
    }


def run(
    db: Session,
    user: User,
    *,
    use_case: str,
    system: str,
    messages: tuple[AIMessage, ...],
    effort: Effort = "medium",
    max_tokens: int = 16000,
) -> AIResponse:
    """Budget check, one provider request, one call-log row. The row is written on failure too."""
    if use_case not in USE_CASES:
        raise ValueError(f"unknown AI use case {use_case}")
    connection = default_connection(db, user)
    provider = registry.get(connection.provider_id)
    state = usage(db, user)
    if state["remaining_tokens"] <= 0:
        raise AIBudgetExceeded(
            "This month's AI token budget is used up. Raise it under Settings → AI, "
            "or wait for next month.",
            {"used_tokens": state["used_tokens"], "budget_tokens": state["budget_tokens"]},
        )
    model = str(
        (connection.config or {}).get(f"model_{use_case}", provider.descriptor.default_model)
    )
    request = AIRequest(
        system=system, messages=messages, model=model, max_tokens=max_tokens, effort=effort
    )
    call = AICall(
        user_id=user.id,
        connection_id=connection.id,
        use_case=use_case,
        provider_id=connection.provider_id,
        model=model,
        outcome="error",
    )
    try:
        response = provider.complete(credentials_of(connection), request)
    except AIProviderError:
        db.add(call)
        db.commit()
        raise
    call.model = response.model
    call.input_tokens = response.input_tokens
    call.output_tokens = response.output_tokens
    call.outcome = "refused" if response.refused else "truncated" if response.truncated else "ok"
    db.add(call)
    db.commit()
    return response
