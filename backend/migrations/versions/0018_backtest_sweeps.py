"""Parameter sweeps and the premium source of an option backtest (D108).

Revision ID: 0018_backtest_sweeps
Revises: 0017_telegram_signals
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_backtest_sweeps"
down_revision: str | None = "0017_telegram_signals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "backtest_sweeps",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "strategy_version_id",
            sa.String(),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("from_ts", TS, nullable=False),
        sa.Column("to_ts", TS, nullable=False),
        sa.Column("split_ts", TS, nullable=False),
        sa.Column("rank_by", sa.String(32), nullable=False),
        sa.Column("combinations", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("result_sha256", sa.String(64), nullable=False),
        sa.Column("finished_at", TS, nullable=False),
    )
    op.create_index("ix_backtest_sweeps_user_id", "backtest_sweeps", ["user_id"])
    op.create_index(
        "ix_backtest_sweeps_strategy_version_id", "backtest_sweeps", ["strategy_version_id"]
    )
    op.create_index("ix_backtest_sweeps_instrument_id", "backtest_sweeps", ["instrument_id"])
    # Option runs only: MODEL or REAL premiums and why. Null for every earlier run.
    op.add_column("backtest_runs", sa.Column("premium_source_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("backtest_runs", "premium_source_json")
    op.drop_index("ix_backtest_sweeps_instrument_id", table_name="backtest_sweeps")
    op.drop_index("ix_backtest_sweeps_strategy_version_id", table_name="backtest_sweeps")
    op.drop_index("ix_backtest_sweeps_user_id", table_name="backtest_sweeps")
    op.drop_table("backtest_sweeps")
