"""Production startup guard (D5): refuse the development JWT secret or the seed password."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import verify_password
from app.db.models import User

DEV_JWT_SECRET = "change-me-in-production"
SEED_PASSWORD = "changeme"  # the password scripts/seed.py gives owner@local


class ProductionConfigError(RuntimeError):
    """The app refuses to start in production with an unsafe setting."""


def is_production(settings: Settings) -> bool:
    return settings.environment.strip().lower() == "production"


def secret_problems(settings: Settings) -> list[str]:
    problems = []
    if settings.jwt_secret.strip() in ("", DEV_JWT_SECRET):
        problems.append(
            "JWT_SECRET is empty or the development default; set a strong secret in .env"
        )
    if not settings.credentials_key.get_secret_value().strip():
        problems.append(
            "CREDENTIALS_KEY is empty; create one with "
            "python -m scripts.generate_credentials_key and set it in .env"
        )
    return problems


def seed_password_problems(db: Session) -> list[str]:
    return [
        f"user {user.email} still has the seed password; reset it with "
        "python -m scripts.create_owner --reset-password --email " + user.email
        for user in db.scalars(select(User))
        if verify_password(SEED_PASSWORD, user.password_hash)
    ]


def assert_production_ready(settings: Settings, session_factory: Callable[[], Session]) -> None:
    """Raise ProductionConfigError listing every problem. Development settings are never checked."""
    if not is_production(settings):
        return
    problems = secret_problems(settings)
    with session_factory() as db:
        problems += seed_password_problems(db)
    if problems:
        raise ProductionConfigError("refusing to start in production: " + "; ".join(problems))
