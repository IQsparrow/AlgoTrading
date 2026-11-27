"""Exchange holiday calendar entered by the owner (D102).

Revision ID: 0015_market_holidays
Revises: 0014_trade_loss_limit
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_market_holidays"
down_revision: str | None = "0014_trade_loss_limit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_holidays",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("market_holidays")
