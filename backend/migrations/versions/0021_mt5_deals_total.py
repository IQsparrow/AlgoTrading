"""MT5: deals are asked for only when the bridge's total differs from what is stored (D114).

Revision ID: 0021_mt5_deals_total
Revises: 0020_mt5_readonly
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_mt5_deals_total"
down_revision: str | None = "0020_mt5_readonly"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("mt5_connections", sa.Column("deals_total", sa.BigInteger(), nullable=True))
    op.add_column("mt5_connections", sa.Column("deals_asked_total", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("mt5_connections", "deals_asked_total")
    op.drop_column("mt5_connections", "deals_total")
