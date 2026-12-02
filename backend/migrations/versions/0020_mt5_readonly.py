"""MT5 bridge step 1: read-only broker data (docs/29 section 10, D113).

Revision ID: 0020_mt5_readonly
Revises: 0019_mt5_connections
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_mt5_readonly"
down_revision: str | None = "0019_mt5_connections"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PRICE = sa.Numeric(28, 10)


def _connection_columns() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("quotes_json", sa.JSON(), nullable=True),
        sa.Column("positions_json", sa.JSON(), nullable=True),
        sa.Column("orders_json", sa.JSON(), nullable=True),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("server_utc_offset_seconds", sa.Integer(), nullable=True),
        sa.Column("symbols_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("watch_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("symbols_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("symbols_asked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("symbols_stamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("symbols_next_chunk", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deals_asked_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _connection_fk() -> sa.ForeignKey:
    return sa.ForeignKey("mt5_connections.id")


def upgrade() -> None:
    for column in _connection_columns():
        op.add_column("mt5_connections", column)

    op.create_table(
        "mt5_symbols",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("connection_id", sa.String(), _connection_fk(), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("base_name", sa.String(64), nullable=False),
        sa.Column("path", sa.String(200), nullable=False, server_default=""),
        sa.Column("description", sa.String(200), nullable=False, server_default=""),
        sa.Column("digits", sa.Integer(), nullable=False),
        sa.Column("point", PRICE, nullable=False),
        sa.Column("contract_size", PRICE, nullable=False),
        sa.Column("tick_size", PRICE, nullable=False),
        sa.Column("tick_value", PRICE, nullable=False),
        sa.Column("volume_min", PRICE, nullable=False),
        sa.Column("volume_max", PRICE, nullable=False),
        sa.Column("volume_step", PRICE, nullable=False),
        sa.Column("currency_base", sa.String(16), nullable=False, server_default=""),
        sa.Column("currency_profit", sa.String(16), nullable=False, server_default=""),
        sa.Column("currency_margin", sa.String(16), nullable=False, server_default=""),
        sa.Column("trade_mode", sa.Integer(), nullable=False),
        sa.Column("calc_mode", sa.Integer(), nullable=False),
        sa.Column("swap_mode", sa.Integer(), nullable=False),
        sa.Column("swap_long", PRICE, nullable=False),
        sa.Column("swap_short", PRICE, nullable=False),
        sa.Column("stops_level", sa.Integer(), nullable=False),
        sa.Column("sessions_json", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connection_id", "name", name="uq_mt5_symbols_name"),
    )
    op.create_index("ix_mt5_symbols_base", "mt5_symbols", ["connection_id", "base_name"])

    op.create_table(
        "mt5_watch",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("connection_id", sa.String(), _connection_fk(), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("connection_id", "symbol", name="uq_mt5_watch_symbol"),
    )

    op.create_table(
        "mt5_deals",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("connection_id", sa.String(), _connection_fk(), nullable=False),
        sa.Column("ticket", sa.BigInteger(), nullable=False),
        sa.Column("order_ticket", sa.BigInteger(), nullable=False),
        sa.Column("position_id", sa.BigInteger(), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False, server_default=""),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("entry", sa.String(8), nullable=False),
        sa.Column("volume", sa.Numeric(24, 6), nullable=False),
        sa.Column("price", PRICE, nullable=False),
        sa.Column("commission", sa.Numeric(20, 6), nullable=False),
        sa.Column("swap", sa.Numeric(20, 6), nullable=False),
        sa.Column("profit", sa.Numeric(20, 6), nullable=False),
        sa.Column("time_msc", sa.BigInteger(), nullable=False),
        sa.Column("magic", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("comment", sa.String(80), nullable=False, server_default=""),
        sa.UniqueConstraint("connection_id", "ticket", name="uq_mt5_deals_ticket"),
    )
    op.create_index("ix_mt5_deals_time", "mt5_deals", ["connection_id", "time_msc"])

    op.create_table(
        "mt5_history_requests",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("connection_id", sa.String(), _connection_fk(), nullable=False),
        sa.Column("symbol", sa.String(64), nullable=False),
        sa.Column("timeframe", sa.String(3), nullable=False),
        sa.Column("from_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("to_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("chunks_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bars_received", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bars_stored", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'expired')",
            name="ck_mt5_history_status",
        ),
    )
    op.create_index(
        "ix_mt5_history_connection", "mt5_history_requests", ["connection_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_mt5_history_connection", table_name="mt5_history_requests")
    op.drop_table("mt5_history_requests")
    op.drop_index("ix_mt5_deals_time", table_name="mt5_deals")
    op.drop_table("mt5_deals")
    op.drop_table("mt5_watch")
    op.drop_index("ix_mt5_symbols_base", table_name="mt5_symbols")
    op.drop_table("mt5_symbols")
    for column in reversed(_connection_columns()):
        op.drop_column("mt5_connections", column.name)
