"""MT5 step 3: strategy bots on a demo account (D116).

Revision ID: 0023_mt5_bots
Revises: 0022_mt5_orders
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_mt5_bots"
down_revision: str | None = "0022_mt5_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # "bot:" plus a 32-character deployment id does not fit in 16.
    with op.batch_alter_table("mt5_orders") as batch:
        batch.alter_column(
            "source", existing_type=sa.String(16), type_=sa.String(40), existing_nullable=False
        )
    op.create_table(
        "mt5_deployments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "connection_id", sa.String(), sa.ForeignKey("mt5_connections.id"), nullable=False
        ),
        sa.Column(
            "strategy_version_id",
            sa.String(),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("timeframe", sa.String(3), nullable=False),
        sa.Column("sizing_method", sa.String(16), nullable=False),
        sa.Column("sizing_value", sa.Numeric(28, 10), nullable=False),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("max_open_positions", sa.Integer(), nullable=False),
        sa.Column("max_trades_per_day", sa.Integer(), nullable=True),
        sa.Column("daily_loss_limit", sa.Numeric(20, 6), nullable=True),
        sa.Column("on_stop", sa.String(8), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("status_note", sa.String(200), nullable=False),
        sa.Column("bars_needed", sa.Integer(), nullable=False),
        sa.Column("warmup_request_id", sa.String(32), nullable=True),
        sa.Column("last_bar_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gap_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gap_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gap_request_id", sa.String(32), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('stopped', 'starting', 'running', 'paused', 'error')",
            name="ck_mt5_deployments_status",
        ),
    )
    op.create_index("ix_mt5_deployments_connection", "mt5_deployments", ["connection_id", "status"])
    op.create_table(
        "mt5_decisions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("mt5_deployments.id"), nullable=False
        ),
        sa.Column("bar_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("values_json", sa.JSON(), nullable=False),
        sa.Column("order_id", sa.String(32), nullable=True),
        sa.Column("approval_id", sa.String(32), nullable=True),
        sa.UniqueConstraint("deployment_id", "bar_ts", name="uq_mt5_decisions_bar"),
    )
    op.create_index("ix_mt5_decisions_deployment", "mt5_decisions", ["deployment_id", "bar_ts"])
    op.create_table(
        "mt5_approvals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "connection_id", sa.String(), sa.ForeignKey("mt5_connections.id"), nullable=False
        ),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("mt5_deployments.id"), nullable=False
        ),
        sa.Column("decision_id", sa.String(32), nullable=False),
        sa.Column("action", sa.String(8), nullable=False),
        sa.Column("plan_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("order_id", sa.String(32), nullable=True),
    )
    op.create_index("ix_mt5_approvals_status", "mt5_approvals", ["connection_id", "status"])
    op.create_table(
        "mt5_bot_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("mt5_deployments.id"), nullable=False
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("text", sa.String(200), nullable=False),
        sa.Column("order_id", sa.String(32), nullable=True),
        sa.UniqueConstraint("deployment_id", "kind", "order_id", name="uq_mt5_bot_events_once"),
    )
    op.create_index("ix_mt5_bot_events_deployment", "mt5_bot_events", ["deployment_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_mt5_bot_events_deployment", table_name="mt5_bot_events")
    op.drop_table("mt5_bot_events")
    op.drop_index("ix_mt5_approvals_status", table_name="mt5_approvals")
    op.drop_table("mt5_approvals")
    op.drop_index("ix_mt5_decisions_deployment", table_name="mt5_decisions")
    op.drop_table("mt5_decisions")
    op.drop_index("ix_mt5_deployments_connection", table_name="mt5_deployments")
    op.drop_table("mt5_deployments")
    with op.batch_alter_table("mt5_orders") as batch:
        batch.alter_column(
            "source", existing_type=sa.String(40), type_=sa.String(16), existing_nullable=False
        )
