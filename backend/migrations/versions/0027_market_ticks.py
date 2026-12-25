"""Tick recorder: recorded trade prints and the list of recorded instruments (C-5, D134).

Revision ID: 0027_market_ticks
Revises: 0026_market_snapshots
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_market_ticks"
down_revision: str | None = "0026_market_snapshots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def upgrade() -> None:
    op.create_table(
        "tick_recordings",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instrument_id", name="uq_tick_recordings_instrument"),
    )
    op.create_table(
        "market_ticks",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
        sa.Column("price", MONEY, nullable=False),
        sa.Column("qty", sa.BigInteger(), nullable=False),
        sa.Column("side", sa.String(1), nullable=False),
        sa.Column("bid", MONEY, nullable=True),
        sa.Column("ask", MONEY, nullable=True),
    )
    op.create_index("ix_market_ticks_instrument_time", "market_ticks", ["instrument_id", "ts_utc"])


def downgrade() -> None:
    op.drop_index("ix_market_ticks_instrument_time", table_name="market_ticks")
    op.drop_table("market_ticks")
    op.drop_table("tick_recordings")
