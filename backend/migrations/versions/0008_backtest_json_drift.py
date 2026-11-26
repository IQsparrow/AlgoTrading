"""Drift fix: backtest JSON columns match their models (plain JSON); the lot index is declared.

Migration 0003 created the backtest JSON columns as JSONB; the models declare plain JSON, so
`alembic check` reported six type changes. This migration converts those columns to JSON. The
cast is lossless. The downgrade restores JSONB. The lot-size index
`ix_instrument_lot_sizes_underlying_symbol` already exists from 0005; the model now declares it.

Revision ID: 0008_backtest_json_drift
Revises: 0007_live_1bd
Create Date: 2026-11-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_backtest_json_drift"
down_revision: str | None = "0007_live_1bd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKTEST_JSON_COLUMNS: tuple[tuple[str, str], ...] = (
    ("backtest_metrics", "metrics_json"),
    ("backtest_runs", "cost_model_json"),
    ("backtest_runs", "config_json"),
    ("backtest_runs", "data_snapshot_json"),
    ("backtest_runs", "report_json"),
    ("backtest_trades", "costs_json"),
)


def upgrade() -> None:
    for table, column in BACKTEST_JSON_COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=postgresql.JSONB(astext_type=sa.Text()),
            type_=sa.JSON(),
            existing_nullable=False,
            postgresql_using=f"{column}::json",
        )


def downgrade() -> None:
    for table, column in BACKTEST_JSON_COLUMNS:
        op.alter_column(
            table,
            column,
            existing_type=sa.JSON(),
            type_=postgresql.JSONB(astext_type=sa.Text()),
            existing_nullable=False,
            postgresql_using=f"{column}::jsonb",
        )
