"""Telegram signal reader: connections, seen chats, signal links and the message log (D107).

Revision ID: 0017_telegram_signals
Revises: 0016_forex
Create Date: 2026-11-28
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017_telegram_signals"
down_revision: str | None = "0016_forex"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "telegram_connections",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reader_id", sa.String(32), nullable=False),
        sa.Column("secrets_encrypted", sa.Text(), nullable=False, server_default=""),
        sa.Column("account_key", sa.String(64), nullable=False),
        sa.Column("account_name", sa.String(64), nullable=False, server_default=""),
        sa.Column("cursor", sa.String(64), nullable=False, server_default=""),
        sa.Column("state", sa.String(16), nullable=False, server_default="ok"),
        sa.Column("last_error", sa.String(200), nullable=False, server_default=""),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_poll_at", TS, nullable=True),
        sa.Column("last_ok_at", TS, nullable=True),
        sa.Column("retry_at", TS, nullable=True),
        sa.Column("updated_at", TS, nullable=True),
        sa.UniqueConstraint("user_id", name="uq_telegram_connection_user"),
        sa.UniqueConstraint("account_key", name="uq_telegram_connection_account"),
    )
    op.create_table(
        "telegram_chats",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column(
            "connection_id", sa.String(), sa.ForeignKey("telegram_connections.id"), nullable=False
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False, server_default=""),
        sa.Column("kind", sa.String(16), nullable=False, server_default=""),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.UniqueConstraint("connection_id", "chat_id", name="uq_telegram_chat_connection_chat"),
    )
    op.create_index("ix_telegram_chats_connection_id", "telegram_chats", ["connection_id"])
    op.create_table(
        "telegram_links",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "connection_id", sa.String(), sa.ForeignKey("telegram_connections.id"), nullable=False
        ),
        sa.Column(
            "deployment_id", sa.String(), sa.ForeignKey("paper_deployments.id"), nullable=False
        ),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("label", sa.String(64), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("status_note", sa.String(200), nullable=False, server_default=""),
        sa.Column("updated_at", TS, nullable=True),
        sa.UniqueConstraint("user_id", "chat_id", "deployment_id", name="uq_telegram_link_target"),
    )
    op.create_index("ix_telegram_links_user_id", "telegram_links", ["user_id"])
    op.create_index("ix_telegram_links_connection_id", "telegram_links", ["connection_id"])
    op.create_index("ix_telegram_links_deployment_id", "telegram_links", ["deployment_id"])
    op.create_table(
        "telegram_messages",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("link_id", sa.String(), sa.ForeignKey("telegram_links.id"), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("edit_version", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("read_at", TS, nullable=False),
        sa.Column("edited", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("forwarded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("excerpt", sa.String(120), nullable=False, server_default=""),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("action", sa.String(16), nullable=True),
        sa.Column("detail", sa.String(200), nullable=False, server_default=""),
        sa.Column("signal_id", sa.String(), nullable=True),
        sa.UniqueConstraint(
            "link_id", "chat_id", "message_id", "edit_version", name="uq_telegram_message_read"
        ),
    )
    op.create_index("ix_telegram_messages_link_id", "telegram_messages", ["link_id"])


def downgrade() -> None:
    op.drop_index("ix_telegram_messages_link_id", table_name="telegram_messages")
    op.drop_table("telegram_messages")
    op.drop_index("ix_telegram_links_deployment_id", table_name="telegram_links")
    op.drop_index("ix_telegram_links_connection_id", table_name="telegram_links")
    op.drop_index("ix_telegram_links_user_id", table_name="telegram_links")
    op.drop_table("telegram_links")
    op.drop_index("ix_telegram_chats_connection_id", table_name="telegram_chats")
    op.drop_table("telegram_chats")
    op.drop_table("telegram_connections")
