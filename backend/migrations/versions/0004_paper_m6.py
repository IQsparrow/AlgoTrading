"""M6 paper trading: deployments, orders, order events, executions, positions, cash ledger,
risk events (docs/04).

Revision ID: 0004_paper_m6
Revises: 0003_backtests_m5
Create Date: 2026-11-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_paper_m6"
down_revision: str | None = "0003_backtests_m5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "paper_deployments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "strategy_version_id",
            sa.String(),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("from_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("slippage_bps", MONEY, nullable=False),
        sa.Column("cost_model_id", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("engine_state_json", _json(), nullable=False),
        sa.UniqueConstraint(
            "account_id", "instrument_id", name="uq_paper_deployment_account_instrument"
        ),
    )
    op.create_index("ix_paper_deployments_account_id", "paper_deployments", ["account_id"])
    op.create_index(
        "ix_paper_deployments_strategy_version_id", "paper_deployments", ["strategy_version_id"]
    )
    op.create_index("ix_paper_deployments_instrument_id", "paper_deployments", ["instrument_id"])

    op.create_table(
        "orders",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("paper_deployments.id"), nullable=True
        ),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("order_type", sa.String(10), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("ref_price", MONEY, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("decided_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_orders_idempotency_key"),
    )
    op.create_index("ix_orders_account_id", "orders", ["account_id"])
    op.create_index("ix_orders_deployment_id", "orders", ["deployment_id"])

    op.create_table(
        "order_events",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.String(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("event_type", sa.String(24), nullable=False),
        sa.Column("payload_json", _json(), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_order_events_order_id", "order_events", ["order_id"])

    op.create_table(
        "executions",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("order_id", sa.String(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("price", MONEY, nullable=False),
        sa.Column("fee", MONEY, nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_executions_order_id", "executions", ["order_id"])
    op.create_index("ix_executions_account_id", "executions", ["account_id"])

    op.create_table(
        "positions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("net_qty", sa.Integer(), nullable=False),
        sa.Column("avg_price", MONEY, nullable=False),
        sa.Column("realized_pnl", MONEY, nullable=False),
        sa.UniqueConstraint("account_id", "instrument_id", name="uq_position_account_instrument"),
    )
    op.create_index("ix_positions_account_id", "positions", ["account_id"])

    op.create_table(
        "cash_ledger",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("entry_type", sa.String(16), nullable=False),
        sa.Column("amount", MONEY, nullable=False),
        sa.Column("balance_after", MONEY, nullable=False),
        sa.Column("ref_order_id", sa.String(), sa.ForeignKey("orders.id"), nullable=True),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cash_ledger_account_id", "cash_ledger", ["account_id"])

    op.create_table(
        "risk_events",
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("paper_deployments.id"), nullable=True
        ),
        sa.Column("order_id", sa.String(), sa.ForeignKey("orders.id"), nullable=True),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(255), nullable=False),
        sa.Column("ts_utc", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_risk_events_account_id", "risk_events", ["account_id"])


def downgrade() -> None:
    op.drop_index("ix_risk_events_account_id", table_name="risk_events")
    op.drop_table("risk_events")
    op.drop_index("ix_cash_ledger_account_id", table_name="cash_ledger")
    op.drop_table("cash_ledger")
    op.drop_index("ix_positions_account_id", table_name="positions")
    op.drop_table("positions")
    op.drop_index("ix_executions_account_id", table_name="executions")
    op.drop_index("ix_executions_order_id", table_name="executions")
    op.drop_table("executions")
    op.drop_index("ix_order_events_order_id", table_name="order_events")
    op.drop_table("order_events")
    op.drop_index("ix_orders_deployment_id", table_name="orders")
    op.drop_index("ix_orders_account_id", table_name="orders")
    op.drop_table("orders")
    op.drop_index("ix_paper_deployments_instrument_id", table_name="paper_deployments")
    op.drop_index("ix_paper_deployments_strategy_version_id", table_name="paper_deployments")
    op.drop_index("ix_paper_deployments_account_id", table_name="paper_deployments")
    op.drop_table("paper_deployments")
