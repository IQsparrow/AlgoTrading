"""Signal sources: deployments can take outside signals; external_signals table (D96).

Revision ID: 0012_external_signals
Revises: 0011_user_roles
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_external_signals"
down_revision: str | None = "0011_user_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("paper_deployments") as batch:
        batch.add_column(
            sa.Column("signal_source", sa.String(16), nullable=False, server_default="rules")
        )
        batch.add_column(sa.Column("signal_token_hash", sa.String(64), nullable=True))
        batch.create_index("ix_paper_deployments_signal_token_hash", ["signal_token_hash"])
    with op.batch_alter_table("paper_deployments") as batch:
        batch.alter_column("signal_source", server_default=None)
    op.create_table(
        "external_signals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("paper_deployments.id"), nullable=False
        ),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("status_reason", sa.String(200), nullable=False, server_default=""),
        sa.Column("bar_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(64), nullable=True),
        sa.UniqueConstraint("deployment_id", "dedupe_key", name="uq_external_signal_dedupe"),
        sa.CheckConstraint(
            "action IN ('ENTER_LONG', 'ENTER_SHORT', 'EXIT')", name="ck_external_signal_action"
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'CONSUMED', 'IGNORED', 'EXPIRED')",
            name="ck_external_signal_status",
        ),
    )
    op.create_index("ix_external_signals_deployment_id", "external_signals", ["deployment_id"])


def downgrade() -> None:
    op.drop_index("ix_external_signals_deployment_id", table_name="external_signals")
    op.drop_table("external_signals")
    with op.batch_alter_table("paper_deployments") as batch:
        batch.drop_index("ix_paper_deployments_signal_token_hash")
        batch.drop_column("signal_token_hash")
        batch.drop_column("signal_source")
