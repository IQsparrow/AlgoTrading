"""Users get a role (owner or member) and an active flag (D95).

Every existing user becomes an owner: until now a server had only its owner.

Revision ID: 0011_user_roles
Revises: 0010_ai
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_user_roles"
down_revision: str | None = "0010_ai"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role", sa.String(16), nullable=False, server_default="owner"))
        batch.add_column(
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch.create_check_constraint("ck_users_role", "role IN ('owner', 'member')")
    # New users are members unless created as owners; the default above was for the backfill.
    with op.batch_alter_table("users") as batch:
        batch.alter_column("role", server_default=None)
        batch.alter_column("is_active", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_role", type_="check")
        batch.drop_column("is_active")
        batch.drop_column("role")
