"""OrderFlow recordings: contracts, sessions, raw files, minute totals and faults (OF-601, D144).

Revision ID: 0028_orderflow_recording
Revises: 0027_market_ticks
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_orderflow_recording"
down_revision: str | None = "0027_market_ticks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE = sa.Numeric(24, 8)
QTY = sa.Numeric(28, 8)


def _big(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.BigInteger(), nullable=nullable)


def _owners() -> list[sa.Column]:
    """The key of a stored minute."""
    return [
        sa.Column(
            "instrument_id", sa.String(), sa.ForeignKey("of_instruments.id"), primary_key=True
        ),
        sa.Column("start_ms", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column(
            "session_id", sa.String(), sa.ForeignKey("of_recording_sessions.id"), primary_key=True
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "of_instruments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("venue", sa.String(32), nullable=False),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("instrument_type", sa.String(16), nullable=False),
        sa.Column("base_asset", sa.String(16), nullable=False),
        sa.Column("quote_asset", sa.String(16), nullable=False),
        sa.Column("tick_size", PRICE, nullable=False),
        sa.Column("step_size", QTY, nullable=False),
        sa.Column("contract_multiplier", QTY, nullable=False),
        sa.Column("data_source", sa.String(32), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "venue", "symbol", "tick_size", "step_size", name="uq_of_instruments_grid"
        ),
    )
    op.create_table(
        "of_recording_sessions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("instrument_id", sa.String(), sa.ForeignKey("of_instruments.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("end_reason", sa.String(200), nullable=False),
        sa.Column("format_version", sa.Integer(), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "status IN ('recording', 'ended', 'interrupted', 'failed')",
            name="ck_of_recording_sessions_status",
        ),
    )
    op.create_index(
        "ix_of_recording_sessions_instrument",
        "of_recording_sessions",
        ["instrument_id", "started_at"],
    )
    op.create_table(
        "of_files",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "session_id", sa.String(), sa.ForeignKey("of_recording_sessions.id"), nullable=False
        ),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("path", sa.String(255), nullable=False),
        *(_big(name) for name in ("first_ms", "last_ms", "first_id", "last_id")),
        sa.Column("rows", sa.Integer(), nullable=False),
        _big("bytes"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.CheckConstraint("kind IN ('depth', 'trade', 'snapshot')", name="ck_of_files_kind"),
        sa.UniqueConstraint("path", name="uq_of_files_path"),
    )
    op.create_index("ix_of_files_session", "of_files", ["session_id", "kind", "first_ms"])
    op.create_table(
        "of_minutes",
        *_owners(),
        *(_big(name) for name in ("open", "high", "low", "close", "buy", "sell")),
        sa.Column("trades", sa.Integer(), nullable=False),
        *(_big(name) for name in ("first_id", "last_id")),
        sa.Column("levels", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_of_minutes_session", "of_minutes", ["session_id"])
    op.create_table(
        "of_heatmap_minutes",
        *_owners(),
        sa.Column("known_seconds", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.LargeBinary(), nullable=True),
        sa.Column("summary", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_of_heatmap_minutes_session", "of_heatmap_minutes", ["session_id"])
    op.create_table(
        "of_quality_events",
        sa.Column(
            "session_id", sa.String(), sa.ForeignKey("of_recording_sessions.id"), primary_key=True
        ),
        sa.Column("number", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        _big("started_ms"),
        *(_big(name, nullable=True) for name in ("ended_ms", "from_id", "to_id")),
        sa.Column("repeats", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("of_quality_events")
    op.drop_index("ix_of_heatmap_minutes_session", table_name="of_heatmap_minutes")
    op.drop_table("of_heatmap_minutes")
    op.drop_index("ix_of_minutes_session", table_name="of_minutes")
    op.drop_table("of_minutes")
    op.drop_index("ix_of_files_session", table_name="of_files")
    op.drop_table("of_files")
    op.drop_index("ix_of_recording_sessions_instrument", table_name="of_recording_sessions")
    op.drop_table("of_recording_sessions")
    op.drop_table("of_instruments")
