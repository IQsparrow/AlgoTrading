"""M5 backtesting: runs, metrics, trades (docs/04 Backtesting).

Revision ID: 0003_backtests_m5
Revises: 0002_strategies_m4
Create Date: 2026-11-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_backtests_m5"
down_revision: str | None = "0002_strategies_m4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MONEY = sa.Numeric(20, 6)


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "strategy_version_id",
            sa.String(),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("timeframe", sa.String(4), nullable=False),
        sa.Column("from_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("to_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("cost_model_json", _json(), nullable=False),
        sa.Column("config_json", _json(), nullable=False),
        sa.Column("data_snapshot_json", _json(), nullable=False),
        sa.Column("report_json", _json(), nullable=False),
        sa.Column("result_sha256", sa.String(64), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_backtest_runs_user_id", "backtest_runs", ["user_id"])
    op.create_index(
        "ix_backtest_runs_strategy_version_id", "backtest_runs", ["strategy_version_id"]
    )
    op.create_index("ix_backtest_runs_instrument_id", "backtest_runs", ["instrument_id"])

    metric_cols = [
        "net_return",
        "cagr",
        "max_drawdown",
        "win_rate",
        "profit_factor",
        "expectancy",
        "avg_win",
        "avg_loss",
        "payoff_ratio",
        "exposure",
        "turnover",
        "sharpe_like",
    ]
    op.create_table(
        "backtest_metrics",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "run_id", sa.String(), sa.ForeignKey("backtest_runs.id"), nullable=False, unique=True
        ),
        *[sa.Column(c, MONEY, nullable=True) for c in metric_cols],
        sa.Column("metrics_json", _json(), nullable=False),
    )

    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), sa.ForeignKey("backtest_runs.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("entry_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", MONEY, nullable=False),
        sa.Column("exit_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exit_price", MONEY, nullable=False),
        sa.Column("exit_reason", sa.String(64), nullable=False),
        sa.Column("gross_pnl", MONEY, nullable=False),
        sa.Column("costs", MONEY, nullable=False),
        sa.Column("pnl", MONEY, nullable=False),
        sa.Column("mae", MONEY, nullable=False),
        sa.Column("mfe", MONEY, nullable=False),
        sa.Column("costs_json", _json(), nullable=False),
    )
    op.create_index("ix_backtest_trades_run_id", "backtest_trades", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_backtest_trades_run_id", table_name="backtest_trades")
    op.drop_table("backtest_trades")
    op.drop_table("backtest_metrics")
    op.drop_index("ix_backtest_runs_instrument_id", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_strategy_version_id", table_name="backtest_runs")
    op.drop_index("ix_backtest_runs_user_id", table_name="backtest_runs")
    op.drop_table("backtest_runs")
