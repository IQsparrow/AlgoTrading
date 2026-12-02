"""MT5 step 2: orders on a demo account, per-connection risk settings (D115).

Revision ID: 0022_mt5_orders
Revises: 0021_mt5_deals_total
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_mt5_orders"
down_revision: str | None = "0021_mt5_deals_total"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_COLUMNS = (
    sa.Column("trading_json", sa.JSON(), nullable=True),
    sa.Column("day_start_date", sa.Date(), nullable=True),
    sa.Column("day_start_balance", sa.Numeric(20, 6), nullable=True),
    sa.Column("risk_max_lots_per_order", sa.Numeric(24, 6), nullable=False, server_default="0.10"),
    sa.Column("risk_max_open_positions", sa.Integer(), nullable=False, server_default="3"),
    sa.Column("risk_max_total_lots", sa.Numeric(24, 6), nullable=False, server_default="0.30"),
    sa.Column("risk_daily_loss_limit", sa.Numeric(20, 6), nullable=True),
    sa.Column("risk_require_stop", sa.Boolean(), nullable=False, server_default=sa.true()),
    sa.Column("risk_kill_switch", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("risk_allowed_symbols", sa.JSON(), nullable=True),
    sa.Column("risk_updated_at", sa.DateTime(timezone=True), nullable=True),
)


def upgrade() -> None:
    for column in NEW_COLUMNS:
        op.add_column("mt5_connections", column.copy())
    op.create_table(
        "mt5_orders",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "connection_id", sa.String(), sa.ForeignKey("mt5_connections.id"), nullable=False
        ),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("side", sa.String(4), nullable=True),
        sa.Column("volume", sa.Numeric(24, 6), nullable=True),
        sa.Column("price", sa.Numeric(28, 10), nullable=True),
        sa.Column("sl", sa.Numeric(28, 10), nullable=True),
        sa.Column("tp", sa.Numeric(28, 10), nullable=True),
        sa.Column("deviation_points", sa.Integer(), nullable=False),
        sa.Column("position_ticket", sa.BigInteger(), nullable=True),
        sa.Column("order_ticket", sa.BigInteger(), nullable=True),
        sa.Column("tag", sa.String(16), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("checks_json", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retcode", sa.Integer(), nullable=True),
        sa.Column("broker_message", sa.String(200), nullable=False),
        sa.Column("result_order_ticket", sa.BigInteger(), nullable=True),
        sa.Column("result_deal_ticket", sa.BigInteger(), nullable=True),
        sa.Column("fill_price", sa.Numeric(28, 10), nullable=True),
        sa.Column("filled_volume", sa.Numeric(24, 6), nullable=True),
        sa.Column("bridge_time_msc", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'sent', 'done', 'rejected', 'expired', 'cancelled', 'unknown')",
            name="ck_mt5_orders_status",
        ),
    )
    op.create_index("ix_mt5_orders_connection", "mt5_orders", ["connection_id", "created_at"])
    op.create_index("ix_mt5_orders_status", "mt5_orders", ["connection_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_mt5_orders_status", table_name="mt5_orders")
    op.drop_index("ix_mt5_orders_connection", table_name="mt5_orders")
    op.drop_table("mt5_orders")
    for column in reversed(NEW_COLUMNS):
        op.drop_column("mt5_connections", column.name)
