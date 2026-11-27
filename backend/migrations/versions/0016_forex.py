"""Forex pair master and a spread on candles (docs/17 P2.1, D104).

Revision ID: 0016_forex
Revises: 0015_market_holidays
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016_forex"
down_revision: str | None = "0015_market_holidays"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def upgrade() -> None:
    op.add_column("candles", sa.Column("spread", MONEY, nullable=True))
    op.create_table(
        "fx_pairs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("base_currency", sa.String(3), nullable=False),
        sa.Column("quote_currency", sa.String(3), nullable=False),
        sa.Column("pip_size", MONEY, nullable=False),
        sa.Column("quote_precision", sa.Integer(), nullable=False),
        sa.Column("contract_size", sa.Integer(), nullable=False, server_default="100000"),
        sa.Column("typical_spread_pips", MONEY, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instrument_id", name="uq_fx_pairs_instrument"),
    )


def downgrade() -> None:
    op.drop_table("fx_pairs")
    op.drop_column("candles", "spread")
