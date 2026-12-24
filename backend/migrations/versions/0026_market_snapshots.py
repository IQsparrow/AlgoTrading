"""Market snapshots: end-of-day stock rows from an imported NSE CM bhavcopy (C-3, D132).

Revision ID: 0026_market_snapshots
Revises: 0025_login_reminder_sends
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026_market_snapshots"
down_revision: str | None = "0025_login_reminder_sends"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def upgrade() -> None:
    op.create_table(
        "market_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("series", sa.String(4), nullable=False),
        sa.Column("isin", sa.String(20), nullable=True),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=True),
        sa.Column("open", MONEY, nullable=False),
        sa.Column("high", MONEY, nullable=False),
        sa.Column("low", MONEY, nullable=False),
        sa.Column("close", MONEY, nullable=False),
        sa.Column("prev_close", MONEY, nullable=False),
        sa.Column("volume", sa.BigInteger(), nullable=False),
        sa.Column("turnover", sa.Numeric(24, 2), nullable=False),
        sa.Column("trades", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "trade_date", "symbol", "series", name="uq_market_snapshots_day_symbol"
        ),
    )
    op.create_index("ix_market_snapshots_trade_date", "market_snapshots", ["trade_date"])


def downgrade() -> None:
    op.drop_index("ix_market_snapshots_trade_date", table_name="market_snapshots")
    op.drop_table("market_snapshots")
