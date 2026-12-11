"""Login reminder sends: one row per IST trading day and slot, so a restart never resends (I-2).

Revision ID: 0025_login_reminder_sends
Revises: 0024_fno_underlyings
Create Date: 2026-12-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_login_reminder_sends"
down_revision: str | None = "0024_fno_underlyings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "login_reminder_sends",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("slot", sa.String(16), nullable=False),
        sa.Column("sent_at_utc", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("day", "slot", name="uq_login_reminder_sends_day_slot"),
        sa.CheckConstraint(
            "slot = 'connected' OR slot LIKE '__:__'", name="ck_login_reminder_sends_slot"
        ),
    )


def downgrade() -> None:
    op.drop_table("login_reminder_sends")
