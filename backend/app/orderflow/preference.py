"""Which feed the owner left running, whether it is recorded, and the rules for alerts, so a
restart brings them back. One `system_controls` row each."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.time import now_utc
from app.db.models import SystemControl

KEY = "orderflow_feed"
RECORD_KEY = "orderflow_recording"
ALERTS_KEY = "orderflow_wall_alerts"
STRATEGY_KEY = "orderflow_strategy_alert"


def save(db: Session, source: str | None, symbol: str | None = None) -> None:
    """None: the owner stopped the feed, and it stays stopped."""
    _set(db, KEY, "" if source is None else f"{source}:{symbol or ''}")


def save_recording(db: Session, on: bool) -> None:
    _set(db, RECORD_KEY, "on" if on else "")


def load_recording(db: Session) -> bool:
    row = db.get(SystemControl, RECORD_KEY)
    return row is not None and row.value == "on"


def save_alerts(db: Session, rules: str) -> None:
    _set(db, ALERTS_KEY, rules)


def load_alerts(db: Session) -> str:
    row = db.get(SystemControl, ALERTS_KEY)
    return "" if row is None else row.value


def save_strategy(db: Session, version_id: str | None) -> None:
    _set(db, STRATEGY_KEY, version_id or "")


def load_strategy(db: Session) -> str | None:
    row = db.get(SystemControl, STRATEGY_KEY)
    return None if row is None or not row.value else row.value


def _set(db: Session, key: str, value: str) -> None:
    row = db.get(SystemControl, key)
    if row is None:
        db.add(SystemControl(key=key, value=value, updated_at=now_utc()))
    else:
        row.value, row.updated_at = value, now_utc()
    db.commit()


def load(db: Session) -> tuple[str, str | None] | None:
    row = db.get(SystemControl, KEY)
    if row is None or not row.value:
        return None
    source, _, symbol = row.value.partition(":")
    return source, symbol or None
