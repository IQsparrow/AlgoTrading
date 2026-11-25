"""Phase 1b-a: lot-size history, instrument-master snapshots, F&O columns (docs/19).

Revision ID: 0005_fno_1b
Revises: 0004_paper_m6
Create Date: 2026-11-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_fno_1b"
down_revision: str | None = "0004_paper_m6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def upgrade() -> None:
    op.add_column(
        "instruments", sa.Column("data_source", sa.String(16), nullable=False, server_default="")
    )
    op.add_column(
        "paper_deployments",
        sa.Column("contract_mode", sa.String(16), nullable=False, server_default="specific"),
    )
    op.add_column("paper_deployments", sa.Column("lots_override", sa.Integer(), nullable=True))
    op.add_column("executions", sa.Column("margin", MONEY, nullable=False, server_default="0"))
    op.add_column(
        "executions",
        sa.Column("cash_model", sa.String(16), nullable=False, server_default="notional"),
    )

    op.create_table(
        "instrument_lot_sizes",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("underlying_symbol", sa.String(50), nullable=False),
        sa.Column("instrument_id", sa.String(64), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.UniqueConstraint(
            "underlying_symbol", "instrument_id", "effective_from", name="uq_lot_size_as_of"
        ),
    )
    op.create_index(
        "ix_instrument_lot_sizes_underlying_symbol", "instrument_lot_sizes", ["underlying_symbol"]
    )

    op.create_table(
        "instrument_master_snapshots",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("snapshot_date", "source", name="uq_snapshot_date_source"),
    )


def downgrade() -> None:
    op.drop_table("instrument_master_snapshots")
    op.drop_index("ix_instrument_lot_sizes_underlying_symbol", table_name="instrument_lot_sizes")
    op.drop_table("instrument_lot_sizes")
    op.drop_column("executions", "cash_model")
    op.drop_column("executions", "margin")
    op.drop_column("paper_deployments", "lots_override")
    op.drop_column("paper_deployments", "contract_mode")
    op.drop_column("instruments", "data_source")
