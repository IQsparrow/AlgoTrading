"""Phase 1b-d: operator controls and live quote snapshots (docs/20, D79, D83).

Revision ID: 0007_live_1bd
Revises: 0006_lot_source_d60
Create Date: 2026-11-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_live_1bd"
down_revision: str | None = "0006_lot_source_d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def upgrade() -> None:
    op.create_table(
        "system_controls",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "live_quote_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bid", MONEY, nullable=True),
        sa.Column("ask", MONEY, nullable=True),
        sa.Column("ltp", MONEY, nullable=True),
        sa.Column("quote_at_utc", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("instrument_id", "ts_utc", name="uq_live_quote_minute"),
    )
    op.create_index(
        "ix_live_quote_snapshots_instrument_id", "live_quote_snapshots", ["instrument_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_live_quote_snapshots_instrument_id", table_name="live_quote_snapshots")
    op.drop_table("live_quote_snapshots")
    op.drop_table("system_controls")
