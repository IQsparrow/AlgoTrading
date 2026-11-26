"""Feed subscription budget (docs/20 section 2.3). The real cap is unknown until the checklist.

A deployment needs its contract, its underlying's live index, and, for an option strategy, the
option window around ATM (every strike in the window, both rights, both expiries). The check
uses the worst case for the window, because the ATM strike is not known at creation time.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ValidationError
from app.db.models import Instrument, PaperDeployment, StrategyVersion
from app.live.master import flattrade_exchange
from app.paper.engine import state_holds_position
from app.strategies.dsl import StrategyDSL

CHAIN_WIDTH = 10  # strikes each side of ATM
CHAIN_EXPIRIES = 2
WINDOW_KEYS = (2 * CHAIN_WIDTH + 1) * 2 * CHAIN_EXPIRIES  # strikes x (CE, PE) x expiries
PAPER_LIVE = "paper-live"


def projected_keys(items: Iterable[tuple[Instrument, bool]]) -> int:
    """Worst-case subscriptions: each contract, each underlying's index, and one full option
    window per underlying that has an option strategy."""
    contracts: set[tuple[str, str]] = set()
    underlyings: set[str] = set()
    windows: set[str] = set()
    for instrument, is_option in items:
        if instrument.instrument_token:
            contracts.add((flattrade_exchange(instrument), instrument.instrument_token))
        if instrument.underlying_symbol is None:
            continue
        underlyings.add(instrument.underlying_symbol)
        if is_option:
            windows.add(instrument.underlying_symbol)
    return len(contracts) + len(underlyings) + len(windows) * WINDOW_KEYS


def held_or_enabled(db: Session) -> list[PaperDeployment]:
    """Paper-live deployments that run: enabled, or paused while still holding a position. A held
    position keeps its contracts subscribed so its bar series has no gap (D89)."""
    rows = db.scalars(select(PaperDeployment).where(PaperDeployment.mode == PAPER_LIVE)).all()
    return [dep for dep in rows if dep.enabled or state_holds_position(dep.engine_state_json)]


def _enabled_items(db: Session, exclude_id: str | None) -> list[tuple[Instrument, bool]]:
    items: list[tuple[Instrument, bool]] = []
    for dep in held_or_enabled(db):
        if dep.id == exclude_id:
            continue
        instrument = db.get(Instrument, dep.instrument_id)
        version = db.get(StrategyVersion, dep.strategy_version_id)
        if instrument is None or version is None:
            continue
        is_option = StrategyDSL.model_validate(version.dsl_json).option is not None
        items.append((instrument, is_option))
    return items


def require_capacity(
    db: Session,
    *,
    instrument: Instrument,
    is_option: bool,
    exclude_deployment_id: str | None = None,
) -> None:
    items = _enabled_items(db, exclude_deployment_id)
    items.append((instrument, is_option))
    needed = projected_keys(items)
    cap = get_settings().live_max_subscriptions
    if needed > cap:
        raise ValidationError(
            f"the live feed would need up to {needed} subscriptions; the cap is {cap} "
            "(LIVE_MAX_SUBSCRIPTIONS). Stop a paper-live deployment first.",
            details={"needed": needed, "cap": cap},
        )
