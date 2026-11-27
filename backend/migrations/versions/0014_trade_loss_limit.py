"""Per-trade loss limit becomes enforced (D100): the old default is switched off.

`risk_profiles.max_trade_loss` was 5000 on every profile, was never enforced, and could not be
edited. Enforcing it as it stood would block most F&O entries without the owner having chosen
that, so profiles still on 5000 are set to 0 (no limit). The owner sets a limit in the app.

Revision ID: 0014_trade_loss_limit
Revises: 0013_rate_sets
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014_trade_loss_limit"
down_revision: str | None = "0013_rate_sets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE risk_profiles SET max_trade_loss = 0 WHERE max_trade_loss = 5000")


def downgrade() -> None:
    op.execute("UPDATE risk_profiles SET max_trade_loss = 5000 WHERE max_trade_loss = 0")
