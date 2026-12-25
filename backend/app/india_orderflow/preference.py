"""Which Indian feed the owner left running, so a restart brings it back. One `system_controls`
row: the source and the user whose token it uses. Never the token."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.models import SystemControl

KEY = "india_orderflow_feed"


def save(db: Session, source: str | None, user_id: str = "") -> None:
    """None: the owner stopped the feed, and it stays stopped."""
    value = "" if source is None else f"{source}:{user_id}"
    row = db.get(SystemControl, KEY)
    if row is None:
        db.add(SystemControl(key=KEY, value=value, updated_at=now_utc()))
    else:
        row.value, row.updated_at = value, now_utc()
    db.commit()


def load(db: Session) -> tuple[str, str] | None:
    row = db.get(SystemControl, KEY)
    if row is None or not row.value:
        return None
    source, _, user_id = row.value.partition(":")
    return source, user_id
