"""Checks for rule-document version 1.5 (D111, docs/28): partial exits and multi-leg options.

Every finding names its path. Both features run in the Indian backtest only; the paper engine,
the live-paper path and the Forex simulator refuse them (`backtest_only_features`).
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from app.core.errors import ValidationError
from app.strategies.dsl import MAX_GROUP_DEPTH, StrategyDSL
from app.strategies.issues import ValidationIssue
from app.strategies.premium_breakout import PREMIUM_BREAKOUT, PREMIUM_GATE, gate_issue

HUNDRED = Decimal(100)
MAX_NET_STOP_PERCENT = Decimal(1000)
VERSION_GATE_TEXT = "requires dsl_schema_version 1.5"
SIGNAL_GATE = "requires dsl_schema_version 1.6"
ORDERFLOW_GATE = "dsl_schema_version 1.7"
GATE_TEXTS = (VERSION_GATE_TEXT, ORDERFLOW_GATE, PREMIUM_GATE)
PARTIAL_EXITS = "partial exits"
MULTI_LEG = "multi-leg options"


class BacktestOnlyFeature(ValidationError):
    """The strategy uses a feature that only the Indian backtest runs (D111). Still a 422."""

    code = "BACKTEST_ONLY_FEATURE"


def backtest_only_features(dsl: StrategyDSL) -> list[str]:
    found: list[str] = []
    if dsl.risk.partial_exits is not None:
        found.append(PARTIAL_EXITS)
    if dsl.options is not None:
        found.append(MULTI_LEG)
    if dsl.premium_breakout is not None:
        found.append(PREMIUM_BREAKOUT)
    return found


def refuse_backtest_only(dsl: StrategyDSL, where: str) -> None:
    """Called by every path that is not the Indian backtest, before anything else is done."""
    found = backtest_only_features(dsl)
    if found:
        raise BacktestOnlyFeature(
            f"this strategy uses {' and '.join(found)}, which run in the Indian backtest only; "
            f"{where} does not support them yet (docs/28, docs/06)",
            details={"features": found, "where": where},
        )


class SignalModelUnsupported(ValidationError):
    """The strategy uses a built-in signal model, and only MT5 bots run those (D117)."""

    code = "SIGNAL_MODEL_UNSUPPORTED"


def refuse_signal_model(dsl: StrategyDSL, where: str) -> None:
    """Called by every engine that cannot run a signal model, before anything else is done."""
    if dsl.signal_model is not None:
        raise SignalModelUnsupported(
            f"this strategy uses the built-in signal model {dsl.signal_model.type}, which only "
            f"MT5 bots run; {where} does not support it (docs/29 section 14)",
            details={"model": dsl.signal_model.type, "where": where},
        )


def version_gate_issues(raw: Any) -> list[ValidationIssue]:
    """Path-named findings for a newer feature in an older document, read from the raw JSON."""
    if not isinstance(raw, dict):
        return []
    issues: list[ValidationIssue] = []
    if raw.get("dsl_schema_version") != "1.6" and raw.get("signal_model") is not None:
        issues.append(ValidationIssue("signal_model", f"a signal model {SIGNAL_GATE}"))
    if raw.get("dsl_schema_version") != "1.7":
        for name in ("entry", "exit", "short_entry", "short_exit"):
            issues.extend(
                ValidationIssue(path, f"an order-flow condition requires {ORDERFLOW_GATE}")
                for path in _orderflow_paths(raw.get(name), name)
            )
    breakout = gate_issue(raw)
    if breakout is not None:
        issues.append(breakout)
    if raw.get("dsl_schema_version") in ("1.5", "1.6", "1.7", "1.8"):
        return issues
    risk = raw.get("risk")
    if isinstance(risk, dict) and risk.get("partial_exits") is not None:
        issues.append(ValidationIssue("risk.partial_exits", f"partial exits {VERSION_GATE_TEXT}"))
    if raw.get("options") is not None:
        issues.append(ValidationIssue("options", f"a list of option legs {VERSION_GATE_TEXT}"))
    return issues


def _orderflow_paths(group: Any, path: str, depth: int = 1) -> Iterator[str]:
    listed = group.get("conditions") if isinstance(group, dict) else None
    if not isinstance(listed, list) or depth > MAX_GROUP_DEPTH:
        return
    for i, cond in enumerate(listed):
        at = f"{path}.conditions[{i}]"
        if isinstance(cond, dict) and cond.get("type") == "orderflow":
            yield at
        else:
            yield from _orderflow_paths(cond, at, depth + 1)


def check_partial_exits(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    partial = dsl.risk.partial_exits
    if partial is None:
        return
    base = "risk.partial_exits"
    if dsl.options is not None:
        errors.append(
            ValidationIssue(
                base, "partial exits cannot be combined with multi-leg options in this version"
            )
        )
        return
    total = sum((step.close_percent for step in partial.steps), Decimal(0))
    if total >= HUNDRED:
        errors.append(
            ValidationIssue(
                f"{base}.steps",
                f"close_percent adds up to {total}; it must stay below 100 so that a remainder "
                "is left for the target, the stop or the exit rules",
            )
        )
    has_atr = any(ind.type == "ATR" for ind in dsl.indicators)
    target = dsl.risk.target
    for i, step in enumerate(partial.steps):
        path = f"{base}.steps[{i}]"
        if dsl.option is not None and step.method in ("atr", "points"):
            errors.append(
                ValidationIssue(
                    f"{path}.method", "option strategies support percent or rr steps only"
                )
            )
        if step.method == "atr" and not has_atr:
            errors.append(ValidationIssue(f"{path}.method", "an ATR step needs an ATR indicator"))
        previous = partial.steps[i - 1] if i else None
        if previous is not None and previous.method == step.method and step.value <= previous.value:
            errors.append(
                ValidationIssue(
                    f"{path}.value",
                    "steps must be in increasing distance; this one is not farther than the "
                    "step before it",
                )
            )
        if target is not None and target.method == step.method and step.value >= target.value:
            errors.append(ValidationIssue(f"{path}.value", "a step must be nearer than the target"))


def check_option_legs(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    legs = dsl.options
    if legs is None:
        return
    if dsl.option is not None:
        errors.append(
            ValidationIssue(
                "options", "use either the single option selector or the list of legs, not both"
            )
        )
    if dsl.short_entry is not None:
        errors.append(
            ValidationIssue(
                "short_entry",
                "a multi-leg strategy has no short rules; each leg says BUY or SELL itself",
            )
        )
    seen: dict[tuple[str, str], int] = {}
    for i, leg in enumerate(legs):
        if leg.expiry != legs[0].expiry:
            errors.append(
                ValidationIssue(
                    f"options[{i}].expiry",
                    "all legs must use the same expiry in this version (no calendar spreads)",
                )
            )
        key = (leg.right, leg.moneyness)
        if key in seen:
            errors.append(
                ValidationIssue(
                    f"options[{i}]",
                    f"this is the same contract as options[{seen[key]}]; use the ratio instead",
                )
            )
        seen.setdefault(key, i)
    risk = dsl.risk
    if risk.stop_loss.method not in ("percent", "points"):
        errors.append(
            ValidationIssue(
                "risk.stop_loss.method",
                "a multi-leg stop is percent or points of the net premium",
            )
        )
    elif risk.stop_loss.method == "percent" and risk.stop_loss.value > MAX_NET_STOP_PERCENT:
        errors.append(
            ValidationIssue(
                "risk.stop_loss.value", f"percent stop must be at most {MAX_NET_STOP_PERCENT}"
            )
        )
    if risk.target is not None and risk.target.method not in ("percent", "points"):
        errors.append(
            ValidationIssue(
                "risk.target.method",
                "a multi-leg target is percent or points of the net premium",
            )
        )
    if risk.trailing_stop.enabled:
        errors.append(
            ValidationIssue(
                "risk.trailing_stop.enabled",
                "a trailing stop is not supported for multi-leg options in this version",
            )
        )
