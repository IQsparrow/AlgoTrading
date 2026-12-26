"""Validate a Strategy DSL document: schema first, then references, limits, and risk rules.

Result shape is `{valid, errors: [{path, message}]}` (docs/05 POST /strategies/validate).
Invalid documents are never stored or evaluated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError as PydanticValidationError

from app.indicators.registry import normalize_params
from app.strategies.checks_v15 import (
    GATE_TEXTS,
    check_option_legs,
    check_partial_exits,
    version_gate_issues,
)
from app.strategies.dsl import (
    INDICATOR_OUTPUTS,
    MAX_GROUP_DEPTH,
    RESERVED_IDS,
    Compare,
    Const,
    Crossover,
    Group,
    IndicatorSpec,
    Operand,
    StrategyDSL,
    split_reference,
)
from app.strategies.issues import ValidationIssue
from app.strategies.orderflow import check_orderflow
from app.strategies.premium_breakout import check_premium_breakout


@dataclass
class ValidationResult:
    dsl: StrategyDSL | None
    errors: list[ValidationIssue] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return self.dsl is not None and not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": [{"path": e.path, "message": e.message} for e in self.errors],
        }


def _format_loc(loc: tuple[Any, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += ("." if out else "") + str(part)
    return out or "root"


def validate_dsl(raw: Any) -> ValidationResult:
    try:
        dsl = StrategyDSL.model_validate(raw)
    except PydanticValidationError as exc:
        gate = version_gate_issues(raw)
        return ValidationResult(
            dsl=None,
            errors=gate
            + [
                ValidationIssue(_format_loc(e["loc"]), e["msg"])
                for e in exc.errors()
                if not (gate and any(text in e["msg"] for text in GATE_TEXTS))
            ],
        )

    errors: list[ValidationIssue] = []
    indicators = _check_indicators(dsl, errors)
    _check_group(dsl.entry, "entry", 1, indicators, errors)
    _check_group(dsl.exit, "exit", 1, indicators, errors)
    if dsl.short_entry is not None and dsl.short_exit is not None:
        _check_group(dsl.short_entry, "short_entry", 1, indicators, errors)
        _check_group(dsl.short_exit, "short_exit", 1, indicators, errors)
    _check_risk(dsl, errors)
    check_partial_exits(dsl, errors)
    check_option_legs(dsl, errors)
    check_orderflow(dsl, errors)
    check_premium_breakout(dsl, errors)
    if errors:
        return ValidationResult(dsl=None, errors=errors)
    return ValidationResult(dsl=dsl)


def _check_indicators(dsl: StrategyDSL, errors: list[ValidationIssue]) -> dict[str, IndicatorSpec]:
    indicators: dict[str, IndicatorSpec] = {}
    for i, ind in enumerate(dsl.indicators):
        path = f"indicators[{i}]"
        if ind.id in RESERVED_IDS:
            errors.append(
                ValidationIssue(f"{path}.id", f"'{ind.id}' is reserved for a price source")
            )
        elif ind.id in indicators:
            errors.append(ValidationIssue(f"{path}.id", f"duplicate indicator id '{ind.id}'"))
        indicators.setdefault(ind.id, ind)
        try:
            normalize_params(ind.type, ind.params)
        except ValueError as exc:
            errors.append(ValidationIssue(f"{path}.params", str(exc)))
    return indicators


def _check_group(
    group: Group,
    path: str,
    depth: int,
    indicators: dict[str, IndicatorSpec],
    errors: list[ValidationIssue],
) -> None:
    if depth > MAX_GROUP_DEPTH:
        errors.append(
            ValidationIssue(path, f"rule groups may nest at most {MAX_GROUP_DEPTH} levels")
        )
        return
    for i, cond in enumerate(group.conditions):
        cpath = f"{path}.conditions[{i}]"
        if isinstance(cond, Group):
            _check_group(cond, cpath, depth + 1, indicators, errors)
            continue
        if isinstance(cond, (Compare, Crossover)):
            if isinstance(cond.left, Const) and isinstance(cond.right, Const):
                errors.append(
                    ValidationIssue(
                        cpath, "at least one side must reference an indicator or price source"
                    )
                )
            _check_operand(cond.left, f"{cpath}.left", indicators, errors)
            _check_operand(cond.right, f"{cpath}.right", indicators, errors)


def _check_operand(
    operand: Operand,
    path: str,
    indicators: dict[str, IndicatorSpec],
    errors: list[ValidationIssue],
) -> None:
    if isinstance(operand, Const):
        return
    source, column = split_reference(operand)
    if source == "price":
        return
    ind = indicators.get(source)
    if ind is None:
        errors.append(
            ValidationIssue(
                path,
                f"unknown reference '{operand}'; define an indicator with that id or use a "
                "price source",
            )
        )
        return
    outputs = INDICATOR_OUTPUTS[ind.type]
    if column not in outputs:
        errors.append(
            ValidationIssue(
                path,
                f"{ind.type} has no output '{column}'; use one of: {', '.join(outputs)}",
            )
        )


def shorts_rejected(dsl: StrategyDSL, segment: str, product: str) -> str | None:
    """Shorts are allowed on FUT/OPT and on equity intraday (MIS). Delivery equity is rejected."""
    if dsl.short_entry is None:
        return None
    if segment in ("FUT", "OPT"):
        return None
    if segment == "EQ" and product == "MIS":
        return None
    return "shorts are allowed only on FUT/OPT and on equity intraday (MIS), not on delivery equity"


def _check_option_stops(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    """ATR and points distances are underlying units; premiums need percent or rr."""
    risk = dsl.risk
    if risk.stop_loss.method != "percent":
        errors.append(
            ValidationIssue("risk.stop_loss.method", "option strategies support percent stops only")
        )
    if risk.target is not None and risk.target.method in ("atr", "points"):
        errors.append(
            ValidationIssue(
                "risk.target.method", "option strategies support percent or rr targets only"
            )
        )
    trailing = risk.trailing_stop
    if trailing.enabled and trailing.method == "atr":
        errors.append(
            ValidationIssue(
                "risk.trailing_stop.method", "option strategies do not support ATR trailing stops"
            )
        )


def _check_risk(dsl: StrategyDSL, errors: list[ValidationIssue]) -> None:
    risk = dsl.risk
    hundred = 100
    if risk.position_sizing.method == "percent_capital" and risk.position_sizing.value > hundred:
        errors.append(
            ValidationIssue("risk.position_sizing.value", "percent_capital must be at most 100")
        )
    # A multi-leg stop is a percent of the net premium; on a credit it may exceed 100 (docs/28).
    if risk.stop_loss.method == "percent" and risk.stop_loss.value > hundred and not dsl.options:
        errors.append(ValidationIssue("risk.stop_loss.value", "percent stop must be at most 100"))
    trailing = risk.trailing_stop
    if (
        trailing.enabled
        and trailing.method == "percent"
        and trailing.value is not None
        and trailing.value > hundred
    ):
        errors.append(
            ValidationIssue("risk.trailing_stop.value", "percent trailing stop must be at most 100")
        )
    if dsl.option is not None or dsl.premium_breakout is not None:
        _check_option_stops(dsl, errors)
    if risk.max_risk_per_trade is not None and risk.max_daily_loss is not None:
        if risk.max_risk_per_trade > risk.max_daily_loss:
            errors.append(
                ValidationIssue(
                    "risk.max_risk_per_trade", "max_risk_per_trade cannot exceed max_daily_loss"
                )
            )
