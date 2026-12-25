"""News and calendar events, their versions and the imported files (N-10).

Revision ID: 0031_news_events
Revises: 0030_india_orderflow_watch
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0031_news_events"
down_revision: str | None = "0030_india_orderflow_watch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _at(name: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _text(name: str, length: int) -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False)


def upgrade() -> None:
    op.create_table(
        "news_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("client_ref", sa.String(80), nullable=False, unique=True),
        sa.Column("latest_version", sa.Integer(), nullable=False),
        _at("created_at"),
    )
    op.create_table(
        "news_event_versions",
        sa.Column("event_id", sa.String(), sa.ForeignKey("news_events.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        _at("known_at"),
        sa.Column("created_by", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        _text("origin", 8),
        sa.Column("backfilled", sa.Boolean(), nullable=False),
        _text("title", 200),
        sa.Column("summary", sa.Text(), nullable=False),
        _text("category", 24),
        _text("status", 12),
        _text("importance", 6),
        _text("country", 2),
        _text("currency", 3),
        _at("scheduled_at", nullable=True),
        sa.Column("scheduled_date_only", sa.Boolean(), nullable=False),
        _at("occurred_at", nullable=True),
        sa.Column("occurred_date_only", sa.Boolean(), nullable=False),
        _at("event_at"),
        sa.Column("actual", sa.Numeric(28, 8), nullable=True),
        sa.Column("consensus", sa.Numeric(28, 8), nullable=True),
        sa.Column("previous", sa.Numeric(28, 8), nullable=True),
        _text("unit", 16),
        _text("source_name", 80),
        _text("source_url", 500),
        sa.CheckConstraint("origin IN ('manual', 'import')", name="ck_news_versions_origin"),
        sa.CheckConstraint(
            "importance IN ('low', 'medium', 'high')", name="ck_news_versions_weight"
        ),
        sa.CheckConstraint(
            "status IN ('scheduled', 'released', 'reported', 'official', 'unverified', "
            "'cancelled')",
            name="ck_news_versions_status",
        ),
        sa.CheckConstraint(
            "scheduled_at IS NOT NULL OR occurred_at IS NOT NULL", name="ck_news_versions_time"
        ),
    )
    op.create_index("ix_news_versions_event_at", "news_event_versions", ["event_at"])
    op.create_index("ix_news_versions_known", "news_event_versions", ["event_id", "known_at"])
    op.create_table(
        "news_import_batches",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        _text("filename", 200),
        sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("created", sa.Integer(), nullable=False),
        sa.Column("changed", sa.Integer(), nullable=False),
        sa.Column("imported_by", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        _at("imported_at"),
    )


def downgrade() -> None:
    op.drop_table("news_import_batches")
    op.drop_table("news_event_versions")
    op.drop_table("news_events")
