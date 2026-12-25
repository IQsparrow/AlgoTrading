"""OrderFlow paper trades and backtests: runs, their trades and their refusals (OF-1201, D151).

Revision ID: 0029_orderflow_paper
Revises: 0028_orderflow_recording
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0029_orderflow_paper"
down_revision: str | None = "0028_orderflow_recording"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE = sa.Numeric(24, 8)
AMOUNT = sa.Numeric(28, 8)


def _json(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.JSON().with_variant(JSONB(), "postgresql"), nullable=nullable)


def _big(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.BigInteger(), nullable=nullable)


def _amount(name: str) -> sa.Column:
    return sa.Column(name, AMOUNT, nullable=False)


def _keys() -> list[sa.Column]:
    return [
        sa.Column(
            "run_id",
            sa.String(),
            sa.ForeignKey("of_runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("seq", sa.Integer(), primary_key=True, autoincrement=False),
    ]


def upgrade() -> None:
    op.create_table(
        "of_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "strategy_version_id",
            sa.String(),
            sa.ForeignKey("strategy_versions.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("instrument_id", sa.String(80), nullable=False),
        _json("contract"),
        _json("settings"),
        _big("from_ms"),
        _big("to_ms", nullable=True),
        _big("done_ms", nullable=True),
        _json("state", nullable=True),
        _json("result", nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('paper', 'backtest')", name="ck_of_runs_kind"),
        sa.CheckConstraint(
            "status IN ('running', 'closing', 'ended', 'cancelled', 'failed')",
            name="ck_of_runs_status",
        ),
    )
    op.create_index("ix_of_runs_user", "of_runs", ["user_id", "created_at"])
    op.create_table(
        "of_run_trades",
        *_keys(),
        sa.Column("side", sa.String(5), nullable=False),
        _amount("qty"),
        _big("signal_ms"),
        _big("entry_ms"),
        sa.Column("entry_price", PRICE, nullable=False),
        _big("exit_ms"),
        sa.Column("exit_price", PRICE, nullable=False),
        sa.Column("exit_reason", sa.String(100), nullable=False),
        sa.Column("stop", PRICE, nullable=False),
        sa.Column("target", PRICE, nullable=True),
        _amount("gross"),
        _amount("fees"),
        _amount("funding"),
        _amount("net"),
        _amount("spread_cost"),
        _amount("slippage_cost"),
        _amount("worst"),
        _amount("best"),
        _big("unseen_ms"),
        _json("entry_features"),
        _json("exit_features"),
        sa.UniqueConstraint("run_id", "signal_ms", name="uq_of_run_trades_signal"),
    )
    op.create_table(
        "of_run_notes",
        *_keys(),
        _big("at_ms"),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("of_run_notes")
    op.drop_table("of_run_trades")
    op.drop_index("ix_of_runs_user", table_name="of_runs")
    op.drop_table("of_runs")
