"""Saved broker connections (D90, D91): create, update, check, and choose the live one.

Every function is scoped to the owning user. Secrets go in encrypted and never come back out
through `to_public`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers import crypto, registry
from app.brokers.contract import BrokerCredentials, BrokerDescriptor, Capability, CheckResult
from app.core.config import get_settings
from app.core.errors import Forbidden, NotFoundError, ValidationError
from app.core.time import now_utc
from app.db.models import ROLE_OWNER, BrokerConnection, User

MAX_LABEL = 64
MAX_VALUE = 2000


def _split(
    descriptor: BrokerDescriptor, values: dict[str, Any]
) -> tuple[dict[str, str], dict[str, str]]:
    known = {spec.name: spec for spec in descriptor.fields}
    unknown = sorted(set(values) - set(known))
    if unknown:
        raise ValidationError(
            f"unknown field(s) for {descriptor.name}: {', '.join(unknown)}",
            {"fields": unknown},
        )
    secrets: dict[str, str] = {}
    config: dict[str, str] = {}
    for name, raw in values.items():
        if raw is None:
            continue
        value = str(raw).strip()
        if len(value) > MAX_VALUE:
            raise ValidationError(f"{known[name].label} is too long")
        (secrets if known[name].secret else config)[name] = value
    return secrets, config


def _label(db: Session, user: User, label: str, *, exclude_id: str | None = None) -> str:
    clean = label.strip()
    if not clean or len(clean) > MAX_LABEL:
        raise ValidationError(f"label must be 1 to {MAX_LABEL} characters")
    clash = db.scalar(
        select(BrokerConnection).where(
            BrokerConnection.user_id == user.id, BrokerConnection.label == clean
        )
    )
    if clash is not None and clash.id != exclude_id:
        raise ValidationError(f"you already have a connection named {clean}")
    return clean


def credentials_of(connection: BrokerConnection) -> BrokerCredentials:
    secrets = crypto.decrypt(get_settings(), connection.secrets_encrypted)
    config = {str(k): str(v) for k, v in (connection.config or {}).items()}
    return BrokerCredentials(secrets=secrets, config=config)


def to_public(connection: BrokerConnection) -> dict[str, Any]:
    """Safe to return from an API: which secrets are set, never their values."""
    descriptor = registry.get(connection.broker_id).descriptor
    try:
        stored = set(crypto.decrypt(get_settings(), connection.secrets_encrypted))
        readable = True
    except crypto.CredentialsUnreadable:
        stored, readable = set(), False
    return {
        "id": connection.id,
        "broker_id": connection.broker_id,
        "broker_name": descriptor.name,
        "label": connection.label,
        "config": dict(connection.config or {}),
        "secrets_set": sorted(n for n in descriptor.field_names(secret=True) if n in stored),
        "secrets_readable": readable,
        "is_live": connection.is_live,
        "live_since": None if connection.live_since is None else connection.live_since.isoformat(),
        "last_check_at": None
        if connection.last_check_at is None
        else connection.last_check_at.isoformat(),
        "last_check_ok": connection.last_check_ok,
        "last_check_message": connection.last_check_message,
        "created_at": connection.created_at.isoformat(),
    }


def list_connections(db: Session, user: User) -> list[BrokerConnection]:
    return list(
        db.scalars(
            select(BrokerConnection)
            .where(BrokerConnection.user_id == user.id)
            .order_by(BrokerConnection.created_at)
        )
    )


def get_connection(db: Session, user: User, connection_id: str) -> BrokerConnection:
    connection = db.get(BrokerConnection, connection_id)
    if connection is None or connection.user_id != user.id:
        raise NotFoundError("broker connection not found")
    return connection


def create_connection(
    db: Session, user: User, *, broker_id: str, label: str, values: dict[str, Any]
) -> BrokerConnection:
    integration = registry.get(broker_id)
    secrets, config = _split(integration.descriptor, values)
    problems = integration.validate(BrokerCredentials(secrets=secrets, config=config))
    if problems:
        raise ValidationError("; ".join(problems), {"problems": problems})
    connection = BrokerConnection(
        user_id=user.id,
        broker_id=broker_id,
        label=_label(db, user, label),
        secrets_encrypted=crypto.encrypt(get_settings(), secrets),
        config=config,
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
    values: dict[str, Any] | None = None,
) -> BrokerConnection:
    """Only the supplied values change. A secret left out keeps its stored value; an empty
    string for a non-secret clears it."""
    connection = get_connection(db, user, connection_id)
    integration = registry.get(connection.broker_id)
    if label is not None:
        connection.label = _label(db, user, label, exclude_id=connection.id)
    if values:
        new_secrets, new_config = _split(integration.descriptor, values)
        current = credentials_of(connection)
        secrets = {**current.secrets, **{k: v for k, v in new_secrets.items() if v}}
        config = {**current.config, **new_config}
        config = {k: v for k, v in config.items() if v}
        problems = integration.validate(BrokerCredentials(secrets=secrets, config=config))
        if problems:
            raise ValidationError("; ".join(problems), {"problems": problems})
        connection.secrets_encrypted = crypto.encrypt(get_settings(), secrets)
        connection.config = config
        connection.last_check_at = None
        connection.last_check_ok = None
        connection.last_check_message = ""
    connection.updated_at = now_utc()
    db.commit()
    db.refresh(connection)
    refresh_live(db)
    return connection


def delete_connection(db: Session, user: User, connection_id: str) -> None:
    connection = get_connection(db, user, connection_id)
    db.delete(connection)
    db.commit()
    refresh_live(db)


def set_live(db: Session, user: User, connection_id: str, live: bool) -> BrokerConnection:
    """At most one live connection per user. Only an owner's connection can be live, because
    the live feed is shared by the whole server (D80, D95)."""
    connection = get_connection(db, user, connection_id)
    if live and user.role != ROLE_OWNER:
        raise Forbidden("only the server owner can choose the live market-data connection")
    descriptor = registry.get(connection.broker_id).descriptor
    if live and Capability.LIVE_QUOTES not in descriptor.capabilities:
        raise ValidationError(f"{descriptor.name} gives no live quotes, so it cannot be live")
    if live:
        for other in list_connections(db, user):
            if other.id != connection.id and other.is_live:
                other.is_live = False
                other.live_since = None
        connection.is_live = True
        connection.live_since = now_utc()
    else:
        connection.is_live = False
        connection.live_since = None
    db.commit()
    db.refresh(connection)
    refresh_live(db)
    return connection


def check_connection(db: Session, user: User, connection_id: str) -> CheckResult:
    connection = get_connection(db, user, connection_id)
    integration = registry.get(connection.broker_id)
    result = integration.check(credentials_of(connection))
    connection.last_check_at = now_utc()
    connection.last_check_ok = result.ok
    connection.last_check_message = result.message[:300]
    db.commit()
    return result


def live_connection(db: Session) -> BrokerConnection | None:
    """The connection that feeds the live runner. One feed per backend process (D80), so with
    several owners the most recently chosen live connection wins. A member's or an inactive
    user's connection never feeds it."""
    return db.scalar(
        select(BrokerConnection)
        .join(User, User.id == BrokerConnection.user_id)
        .where(
            BrokerConnection.is_live.is_(True),
            User.role == ROLE_OWNER,
            User.is_active.is_(True),
        )
        .order_by(BrokerConnection.live_since.desc())
        .limit(1)
    )


def refresh_live(db: Session) -> None:
    """Push the live connection's broker and values to the live runtime; .env when none."""
    from app.live.runtime import set_live

    connection = live_connection(db)
    if connection is None:
        set_live(None, None)
        return
    try:
        set_live(connection.broker_id, credentials_of(connection))
    except crypto.CredentialsUnreadable:
        set_live(None, None)
