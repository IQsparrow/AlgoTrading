"""F&O underlyings and contract-file imports from the broker's files (D119).

Revision ID: 0024_fno_underlyings
Revises: 0023_mt5_bots
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0024_fno_underlyings"
down_revision: str | None = "0023_mt5_bots"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The offline sample (docs/19): the five names that were hard-coded before this migration. They
# stay as a labelled sample until a real contract file replaces their rows.
SAMPLE = (
    ("NIFTY", "NIFTY 50 (offline sample)", "index", ["NIFTY 50"]),
    ("BANKNIFTY", "NIFTY BANK (offline sample)", "index", ["NIFTY BANK"]),
    ("RELIANCE", "RELIANCE (offline sample)", "stock", []),
    ("TCS", "TCS (offline sample)", "stock", []),
    ("HDFCBANK", "HDFCBANK (offline sample)", "stock", []),
)


def upgrade() -> None:
    with op.batch_alter_table("instruments") as batch:
        batch.add_column(
            sa.Column("tradable", sa.Boolean(), nullable=False, server_default=sa.true())
        )
    table = op.create_table(
        "fno_underlyings",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("key", sa.String(50), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("segment", sa.String(4), nullable=False),
        sa.Column(
            "spot_instrument_id", sa.String(), sa.ForeignKey("instruments.id"), nullable=True
        ),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("strike_step", sa.Numeric(20, 6), nullable=True),
        sa.Column("expiries", sa.JSON(), nullable=False),
        sa.Column("first_seen", sa.Date(), nullable=True),
        sa.Column("last_seen", sa.Date(), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("sample", sa.Boolean(), nullable=False),
        sa.CheckConstraint("kind IN ('index', 'stock')", name="ck_fno_underlying_kind"),
        sa.CheckConstraint(
            "source IN ('scrip_master', 'synthetic_sample')", name="ck_fno_underlying_source"
        ),
    )
    op.create_index("ix_fno_underlyings_key", "fno_underlyings", ["key"], unique=True)
    op.create_table(
        "fno_master_imports",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("trigger", sa.String(10), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(300), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("counts_json", sa.JSON(), nullable=False),
        sa.CheckConstraint("status IN ('ok', 'unchanged', 'failed')", name="ck_fno_import_status"),
    )
    op.create_index("ix_fno_master_imports_kind", "fno_master_imports", ["kind", "started_at"])
    now = datetime.now(UTC)
    op.bulk_insert(
        table,
        [
            {
                "id": f"{index:032x}",
                "created_at": now,
                "key": key,
                "display_name": name,
                "kind": kind,
                "segment": "NFO",
                "spot_instrument_id": None,
                "aliases": aliases,
                "active": True,
                "strike_step": None,
                "expiries": {},
                "first_seen": None,
                "last_seen": None,
                "source": "synthetic_sample",
                "sample": True,
            }
            for index, (key, name, kind, aliases) in enumerate(SAMPLE, start=1)
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_fno_master_imports_kind", table_name="fno_master_imports")
    op.drop_table("fno_master_imports")
    op.drop_index("ix_fno_underlyings_key", table_name="fno_underlyings")
    op.drop_table("fno_underlyings")
    with op.batch_alter_table("instruments") as batch:
        batch.drop_column("tradable")
