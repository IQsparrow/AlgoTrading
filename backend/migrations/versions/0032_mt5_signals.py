"""Outside signals for MT5 bots: a signal queue, the bot's signal source, and Telegram links that
may point at an MT5 bot (D155).

Revision ID: 0032_mt5_signals
Revises: 0031_news_events
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_mt5_signals"
down_revision: str | None = "0031_news_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column(
        "mt5_deployments",
        sa.Column("signal_source", sa.String(8), nullable=False, server_default="rules"),
    )
    op.create_check_constraint(
        "ck_mt5_deployments_signal_source",
        "mt5_deployments",
        "signal_source IN ('rules', 'external')",
    )
    op.create_table(
        "mt5_signals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("mt5_deployments.id"), nullable=False
        ),
        sa.Column("action", sa.String(12), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("dedupe_key", sa.String(80), nullable=False),
        sa.Column("note", sa.String(200), nullable=False, server_default=""),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("detail", sa.String(200), nullable=False, server_default=""),
        sa.Column("received_at", TS, nullable=False),
        sa.Column("settled_at", TS, nullable=True),
        sa.Column("decision_id", sa.String(32), nullable=True),
        sa.UniqueConstraint("deployment_id", "dedupe_key", name="uq_mt5_signals_once"),
        sa.CheckConstraint(
            "action IN ('ENTER_LONG', 'ENTER_SHORT', 'EXIT')", name="ck_mt5_signals_action"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'taken', 'not_taken', 'expired', 'replaced')",
            name="ck_mt5_signals_status",
        ),
    )
    op.create_index(
        "ix_mt5_signals_deployment", "mt5_signals", ["deployment_id", "status", "received_at"]
    )
    op.add_column(
        "telegram_links",
        sa.Column(
            "mt5_deployment_id", sa.String(), sa.ForeignKey("mt5_deployments.id"), nullable=True
        ),
    )
    op.create_index("ix_telegram_links_mt5_deployment_id", "telegram_links", ["mt5_deployment_id"])
    op.alter_column("telegram_links", "deployment_id", existing_type=sa.String(), nullable=True)
    op.create_unique_constraint(
        "uq_telegram_link_mt5_target", "telegram_links", ["user_id", "chat_id", "mt5_deployment_id"]
    )
    op.create_check_constraint(
        "ck_telegram_links_one_target",
        "telegram_links",
        "(deployment_id IS NULL) <> (mt5_deployment_id IS NULL)",
    )


def downgrade() -> None:
    # A link to an MT5 bot has no paper deployment to fall back to: it goes, with its message log.
    op.execute(
        "DELETE FROM telegram_messages WHERE link_id IN "
        "(SELECT id FROM telegram_links WHERE mt5_deployment_id IS NOT NULL)"
    )
    op.execute("DELETE FROM telegram_links WHERE mt5_deployment_id IS NOT NULL")
    op.drop_constraint("ck_telegram_links_one_target", "telegram_links", type_="check")
    op.drop_constraint("uq_telegram_link_mt5_target", "telegram_links", type_="unique")
    op.alter_column("telegram_links", "deployment_id", existing_type=sa.String(), nullable=False)
    op.drop_index("ix_telegram_links_mt5_deployment_id", table_name="telegram_links")
    op.drop_column("telegram_links", "mt5_deployment_id")
    op.drop_index("ix_mt5_signals_deployment", table_name="mt5_signals")
    op.drop_table("mt5_signals")
    op.drop_constraint("ck_mt5_deployments_signal_source", "mt5_deployments", type_="check")
    op.drop_column("mt5_deployments", "signal_source")
