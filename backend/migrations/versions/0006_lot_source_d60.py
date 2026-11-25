"""D60: constrain lot-size source and rebuild the SYNTHETIC series from the first synthetic session.

Revision ID: 0006_lot_source_d60
Revises: 0005_fno_1b
Create Date: 2026-11-26
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

from app.core.time import now_utc
from app.data.synthetic import first_synthetic_session

revision: str = "0006_lot_source_d60"
down_revision: str | None = "0005_fno_1b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_SOURCE = "synthetic"
SYNTHETIC = "SYNTHETIC"
CHECK_NAME = "ck_lot_size_source"

lot_sizes = sa.table(
    "instrument_lot_sizes",
    sa.column("id", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("underlying_symbol", sa.String()),
    sa.column("instrument_id", sa.String()),
    sa.column("effective_from", sa.Date()),
    sa.column("lot_size", sa.Integer()),
    sa.column("source", sa.String()),
)


def rebuild_synthetic_lots(conn: sa.Connection, now: datetime) -> int:
    """Replace pre-D60 lowercase rows with one SYNTHETIC series per underlying.

    The series starts at the first synthetic session at upgrade time. Returns the number of
    underlyings rebuilt; a database without legacy rows is left untouched.
    """
    legacy = conn.execute(
        sa.select(lot_sizes.c.underlying_symbol, lot_sizes.c.lot_size)
        .where(lot_sizes.c.source == LEGACY_SOURCE)
        .order_by(lot_sizes.c.effective_from.desc())
    ).all()
    if not legacy:
        return 0
    conn.execute(sa.delete(lot_sizes).where(lot_sizes.c.source == LEGACY_SOURCE))

    latest: dict[str, int] = {}
    for underlying, lot_size in legacy:
        latest.setdefault(underlying, lot_size)

    start = first_synthetic_session(now)
    for underlying, lot_size in latest.items():
        has_series = conn.execute(
            sa.select(lot_sizes.c.id).where(
                lot_sizes.c.underlying_symbol == underlying,
                lot_sizes.c.instrument_id == "",
                lot_sizes.c.source == SYNTHETIC,
            )
        ).first()
        if has_series is None:
            conn.execute(
                sa.insert(lot_sizes).values(
                    id=uuid.uuid4().hex,
                    created_at=now,
                    underlying_symbol=underlying,
                    instrument_id="",
                    effective_from=start,
                    lot_size=lot_size,
                    source=SYNTHETIC,
                )
            )
    return len(latest)


def upgrade() -> None:
    rebuild_synthetic_lots(op.get_bind(), now_utc())
    op.create_check_constraint(
        CHECK_NAME, "instrument_lot_sizes", "source IN ('SYNTHETIC', 'SCRIP_MASTER')"
    )


def downgrade() -> None:
    # Pre-D60 rows are not restored; the rebuilt SYNTHETIC series is kept.
    op.drop_constraint(CHECK_NAME, "instrument_lot_sizes", type_="check")
