"""The owner's watch list: which names the Indian feed follows, most important first. It never
names an expiring contract; `instruments.resolve` works those out each day."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.models import IndiaOrderflowWatch
from app.fno.underlyings import EXCHANGE_OF_SEGMENT, get_underlying, resolve_underlying
from app.india_orderflow.instruments import Watch

MAX_STRIKES_AROUND = 5
MAX_EXPIRIES = 3
DEFAULT = (Watch("NIFTY", strikes_around=0), Watch("BANKNIFTY"))  # until the owner saves a list


def most_contracts(watch: Watch) -> int:
    """How many contracts one name can take: the index or share itself, futures, and a call and a
    put for each strike of each expiry. Fewer when the exchange lists fewer."""
    options = 0
    if watch.strikes_around is not None:
        options = 2 * (2 * watch.strikes_around + 1) * watch.option_expiries
    return int(watch.spot) + int(watch.future) + int(watch.next_future) + options


def load(db: Session, user_id: str) -> tuple[list[Watch], bool]:
    """The list, and whether the owner chose it (False: it is the one everybody starts with)."""
    rows = db.scalars(
        select(IndiaOrderflowWatch)
        .where(IndiaOrderflowWatch.user_id == user_id)
        .order_by(IndiaOrderflowWatch.position)
    ).all()
    if not rows:
        return list(DEFAULT), False
    return [
        Watch(
            row.underlying,
            exchange=row.exchange,
            future=row.future,
            next_future=row.next_future,
            strikes_around=row.strikes_around,
            option_expiries=row.option_expiries,
        )
        for row in rows
    ], True


def save(db: Session, user_id: str, wanted: Sequence[Watch], limit: int) -> None:
    """Replaces the list. Refused when a name is not in the F&O list, comes twice, or when the
    whole could take more contracts than the feed streams."""
    rows: list[IndiaOrderflowWatch] = []
    for position, watch in enumerate(wanted):
        key = resolve_underlying(db, watch.underlying, active_only=True)
        known = None if key is None else get_underlying(db, key)
        if known is None:
            raise ValidationError(
                f"{watch.underlying} is not in the current list of F&O names",
                details={"underlying": watch.underlying},
            )
        if any(row.underlying == known.key for row in rows):
            raise ValidationError(
                f"{known.key} is on the list twice", details={"underlying": known.key}
            )
        rows.append(
            IndiaOrderflowWatch(
                user_id=user_id,
                underlying=known.key,
                exchange=EXCHANGE_OF_SEGMENT[known.segment],
                position=position,
                future=watch.future,
                next_future=watch.next_future,
                strikes_around=watch.strikes_around,
                option_expiries=watch.option_expiries,
            )
        )
    total = sum(map(most_contracts, wanted))
    if total > limit:
        raise ValidationError(
            f"This list can take {total} contracts; the feed streams {limit} at most. "
            "Choose fewer strikes, expiries or names.",
            details={"contracts": total, "limit": limit},
        )
    db.execute(delete(IndiaOrderflowWatch).where(IndiaOrderflowWatch.user_id == user_id))
    db.add_all(rows)
    db.commit()
