"""The owner's watch list for the Indian order flow (IOF-034).

Revision ID: 0030_india_orderflow_watch
Revises: 0029_orderflow_paper
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_india_orderflow_watch"
down_revision: str | None = "0029_orderflow_paper"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "india_orderflow_watch",
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("underlying", sa.String(50), primary_key=True),
        sa.Column("exchange", sa.String(4), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("future", sa.Boolean(), nullable=False),
        sa.Column("next_future", sa.Boolean(), nullable=False),
        sa.Column("strikes_around", sa.Integer(), nullable=True),
        sa.Column("option_expiries", sa.Integer(), nullable=False),
        sa.CheckConstraint("exchange IN ('NSE', 'BSE')", name="ck_india_of_watch_exchange"),
        sa.CheckConstraint("strikes_around BETWEEN 0 AND 5", name="ck_india_of_watch_strikes"),
        sa.CheckConstraint("option_expiries BETWEEN 1 AND 3", name="ck_india_of_watch_expiries"),
    )


def downgrade() -> None:
    op.drop_table("india_orderflow_watch")
