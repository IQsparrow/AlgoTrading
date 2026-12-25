"""Global kill switch (D79): one switch for every paper account. Exits are not blocked."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.events import kill_switch
from app.alerts.service import notify
from app.db.models import Account, RiskEvent, RiskProfile, SystemControl, User
from app.paper.risk import RULE_GLOBAL_KILL

GLOBAL_KILL_KEY = "global_kill_switch"
ON = "on"
OFF = "off"


def global_kill_on(db: Session) -> bool:
    row = db.get(SystemControl, GLOBAL_KILL_KEY)
    return row is not None and row.value == ON


def entries_killed(db: Session, profile: RiskProfile) -> bool:
    """Whether a kill switch blocks new entries on this account: its own or the global one (D79).
    Exits are never blocked."""
    return profile.kill_switch or global_kill_on(db)


def set_global_kill(db: Session, user: User, enabled: bool, now: datetime) -> bool:
    row = db.get(SystemControl, GLOBAL_KILL_KEY)
    was_on = row is not None and row.value == ON
    if row is None:
        row = SystemControl(key=GLOBAL_KILL_KEY, value=OFF, updated_at=now)
        db.add(row)
    row.value = ON if enabled else OFF
    row.updated_at = now
    reason = "global kill switch on: new entries are blocked on every account"
    if not enabled:
        reason = "global kill switch off"
    accounts = db.scalars(
        select(Account).where(Account.user_id == user.id, Account.mode == "paper")
    ).all()
    for account in accounts:
        db.add(
            RiskEvent(
                account_id=account.id,
                deployment_id=None,
                order_id=None,
                rule=RULE_GLOBAL_KILL,
                decision="INFO",
                reason=reason,
                ts_utc=now,
            )
        )
    db.commit()
    if was_on != enabled:
        notify(kill_switch(enabled, "global", "all accounts"))
    return enabled
