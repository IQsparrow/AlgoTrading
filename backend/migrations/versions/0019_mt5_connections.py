"""MT5 bridge connections (docs/29 step 0, D112).

Revision ID: 0019_mt5_connections
Revises: 0018_backtest_sweeps
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_mt5_connections"
down_revision: str | None = "0018_backtest_sweeps"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mt5_connections",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("bridge_version", sa.String(16), nullable=False, server_default=""),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("account_json", sa.JSON(), nullable=True),
        sa.Column("terminal_json", sa.JSON(), nullable=True),
        sa.Column("quote_json", sa.JSON(), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_mt5_connections_token_hash"),
    )
    op.create_index("ix_mt5_connections_user_id", "mt5_connections", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_mt5_connections_user_id", table_name="mt5_connections")
    op.drop_table("mt5_connections")
