"""Checks for rule-document version 1.8 (D157): the option premium breakout.

Every finding names its path. The feature runs in the Indian backtest only; every other engine
refuses it through `checks_v15.backtest_only_features`.
"""

from __future__ import annotations

from datetime import time
from decimal import Decimal
from typing import Any

from app.strategies.dsl import StrategyDSL
from app.strategies.issues import ValidationIssue

PREMIUM_BREAKOUT = "an option premium breakout"
PREMIUM_GATE = "requires dsl_schema_version 1.8"
BASE = "premium_breakout"
SESSION_OPEN = time(9, 15)
SESSION_CLOSE = time(15, 30)
MAX_RISE_PERCENT = Decimal(1000)


def gate_issue(raw: dict[str, Any]) -> ValidationIssue | None:
    """A path-named finding for the block in a document of an older version."""
    if raw.get("dsl_schema_version") != "1.8" and raw.get(BASE) is not None:
        return ValidationIssue(BASE, f"a premium breakout {PREMIUM_GATE}")
    return None


def check_premium_breakout(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    spec = dsl.premium_breakout
    if spec is None:
        return

    def refuse(path: str, message: str) -> None:
        errors.append(ValidationIssue(path, message))

    alone = "cannot be combined with a premium breakout, which picks the option itself"
    if dsl.option is not None:
        refuse("option", f"an option selector {alone}")
    if dsl.options is not None:
        refuse("options", f"option legs {alone}")
    if dsl.short_entry is not None:
        refuse("short_entry", "a premium breakout only buys an option; it has no short rules")
    if dsl.risk.partial_exits is not None:
        refuse("risk.partial_exits", "partial exits are not supported with a premium breakout")
    if dsl.context.timeframe == "1d":
        refuse("context.timeframe", "a premium breakout needs an intraday timeframe")

    at = time.fromisoformat(spec.reference_time)
    if not SESSION_OPEN <= at < SESSION_CLOSE:
        refuse(f"{BASE}.reference_time", "the reference time must be from 09:15 to 15:29 IST")
    session = dsl.context.session_filter
    if session is not None and at >= time.fromisoformat(session.end):
        refuse(
            f"{BASE}.reference_time",
            "the reference time must be earlier than the entry session end, or no entry is "
            "ever allowed",
        )
    exit_time = dsl.context.exit_time
    if exit_time is not None and at >= time.fromisoformat(exit_time):
        refuse(f"{BASE}.reference_time", "the reference time must be earlier than the exit time")
    if spec.rise.method == "percent" and spec.rise.value > MAX_RISE_PERCENT:
        refuse(f"{BASE}.rise.value", f"a percent rise must be at most {MAX_RISE_PERCENT}")
