"""SQLAlchemy 2.x engine, session, and declarative base."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import get_settings
from app.core.time import now_utc

settings = get_settings()

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _init() -> None:
    """Lazily create the engine/session so importing the app never requires a live DB driver."""
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)


def __getattr__(name: str) -> Any:
    # Module-level lazy access for `engine` and `SessionLocal`.
    if name == "engine":
        _init()
        return _engine
    if name == "SessionLocal":
        _init()
        return _SessionLocal
    raise AttributeError(name)


class Base(DeclarativeBase):
    pass


class UUIDMixin:
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: uuid.uuid4().hex)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


def get_db() -> Iterator[Session]:
    _init()
    assert _SessionLocal is not None
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_engine() -> Engine:
    _init()
    assert _engine is not None
    return _engine
