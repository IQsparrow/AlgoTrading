"""Parameter sweep (D108): one stored strategy version replayed over a grid of parameter values.

Every combination is an in-memory copy of the rule document with the swept values replaced. It is
checked by the normal validator and replayed by the normal simulators. A variant is never saved
as a strategy version and no backtest run is stored for it: only the sweep result is stored.

A sweep invites overfitting, so the range is always split. Combinations are ranked on the
in-sample part only, and the same combination's out-of-sample numbers are reported beside it.
"""

from __future__ import annotations

import copy
import itertools
import re
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any, Final

from sqlalchemy.orm import Session

from app.backtest.service import (
    BacktestParams,
    BacktestRefused,
    PreparedRun,
    _jsonable,
    _load_owned_version,
    canonical_sha256,
    prepare_backtest,
)
from app.core.errors import ValidationError
from app.core.money import money
from app.core.time import IST, as_utc, now_utc, to_ist
from app.data.broker_history import SYNTHETIC_SOURCES
from app.db.models import BacktestSweep, User
from app.strategies.validator import validate_dsl

MAX_PARAMETERS: Final = 3
MAX_VALUES: Final = 10
MAX_COMBINATIONS: Final = 100
MIN_SPLIT_PERCENT: Final = 10
MAX_SPLIT_PERCENT: Final = 90
DEFAULT_SPLIT_PERCENT: Final = 70
MUCH_WORSE_FRACTION: Final = Decimal("0.5")
MAX_REASON: Final = 400

# Ranking metric -> True when a higher value is better.
RANK_METRICS: Final[dict[str, bool]] = {
    "net_return": True,
    "sharpe_like": True,
    "profit_factor": True,
    "expectancy": True,
    "win_rate": True,
    "max_drawdown": False,
}
PART_METRICS: Final = (
    "net_return",
    "net_pnl",
    "final_equity",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "expectancy",
    "sharpe_like",
    "total_costs",
)

_INDICATOR = re.compile(r"^indicators\.([a-z][a-z0-9_]{0,31})\.params\.([a-z_]{1,32})$")
_RISK = re.compile(
    r"^risk\.(?:(?:position_sizing|stop_loss|target|trailing_stop)\.value"
    r"|max_risk_per_trade|max_daily_loss)$"
)
_CONST = re.compile(
    r"^(?:entry|exit|short_entry|short_exit)(?:\.conditions\[\d{1,2}\])+\.(?:left|right)\.const$"
)
_STEP = re.compile(r"^([a-z_]+)(?:\[(\d{1,2})\])?$")
_NUMBER = re.compile(r"^-?\d{1,12}(\.\d{1,8})?$")
ALLOWED_PATHS: Final = (
    "indicators.<indicator id>.params.<name> (whole numbers)",
    "risk.position_sizing.value",
    "risk.stop_loss.value",
    "risk.target.value",
    "risk.trailing_stop.value",
    "risk.max_risk_per_trade",
    "risk.max_daily_loss",
    "<entry|exit|short_entry|short_exit>.conditions[n]...<left|right>.const",
)

Value = int | str


@dataclass(frozen=True)
class SweepParameter:
    path: str
    values: tuple[Value, ...]


@dataclass(frozen=True)
class SweepParams:
    backtest: BacktestParams
    parameters: tuple[SweepParameter, ...]
    rank_by: str = "net_return"
    split_ts: datetime | None = None
    split_percent: int | None = None


def _check_value(path: str, value: object) -> Value:
    """Whole numbers or decimal strings only. A float never reaches a rule document."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValidationError(
            "sweep values must be strings or whole numbers, never floats",
            details={"path": path, "value": repr(value)},
        )
    if _INDICATOR.match(path):
        if not isinstance(value, int):
            raise ValidationError(
                "an indicator setting takes whole numbers, not strings",
                details={"path": path, "value": value},
            )
        return value
    if isinstance(value, str) and not _NUMBER.match(value):
        raise ValidationError(
            "a sweep value must be a plain number such as 2 or \"1.5\"",
            details={"path": path, "value": value},
        )
    return value


def _check_grid(parameters: tuple[SweepParameter, ...]) -> int:
    """Refuse a grid outside the caps. Returns the number of combinations."""
    if not parameters:
        raise ValidationError("a sweep needs at least one parameter")
    if len(parameters) > MAX_PARAMETERS:
        raise ValidationError(
            f"a sweep takes at most {MAX_PARAMETERS} parameters; {len(parameters)} were sent",
            details={"max_parameters": MAX_PARAMETERS},
        )
    seen: set[str] = set()
    total = 1
    for parameter in parameters:
        path = parameter.path
        if path in seen:
            raise ValidationError("a parameter is listed twice", details={"path": path})
        seen.add(path)
        if not (_INDICATOR.match(path) or _RISK.match(path) or _CONST.match(path)):
            raise ValidationError(
                "this part of the strategy cannot be swept",
                details={"path": path, "allowed": list(ALLOWED_PATHS)},
            )
        if not parameter.values:
            raise ValidationError("a parameter needs at least one value", details={"path": path})
        if len(parameter.values) > MAX_VALUES:
            raise ValidationError(
                f"a parameter takes at most {MAX_VALUES} values; "
                f"{path} has {len(parameter.values)}",
                details={"path": path, "max_values": MAX_VALUES},
            )
        numbers = [Decimal(str(_check_value(path, v))) for v in parameter.values]
        if len(set(numbers)) != len(numbers):
            raise ValidationError("a value is listed twice", details={"path": path})
        total *= len(parameter.values)
    if total > MAX_COMBINATIONS:
        raise ValidationError(
            f"this grid has {total} combinations; a sweep runs at most {MAX_COMBINATIONS}. "
            "Use fewer parameters or fewer values.",
            details={"combinations": total, "max_combinations": MAX_COMBINATIONS},
        )
    return total


def _slot(doc: dict[str, Any], path: str) -> tuple[Any, Any]:
    """The container and key a path points at. The value must already exist in the document: a
    sweep changes values, it never adds a rule."""
    missing = ValidationError(
        "this strategy version has no value at that path", details={"path": path}
    )
    indicator = _INDICATOR.match(path)
    if indicator:
        wanted, name = indicator.group(1), indicator.group(2)
        for spec in doc.get("indicators", []):
            if spec.get("id") == wanted:
                params = spec.get("params")
                if not isinstance(params, dict) or name not in params:
                    raise missing
                return params, name
        raise missing
    node: Any = doc
    steps = path.split(".")
    for position, step in enumerate(steps):
        matched = _STEP.match(step)
        if matched is None or not isinstance(node, dict) or node.get(matched.group(1)) is None:
            raise missing
        key: Any = matched.group(1)
        last = position == len(steps) - 1
        if matched.group(2) is not None:
            items = node[key]
            index = int(matched.group(2))
            if not isinstance(items, list) or index >= len(items):
                raise missing
            node, key = items, index
        if last:
            if isinstance(node[key], (dict, list)):
                raise missing
            return node, key
        node = node[key]
    raise missing


def _stored(doc: dict[str, Any], path: str) -> Any:
    container, key = _slot(doc, path)
    return container[key]


def _split(params: SweepParams, bar_times: tuple[datetime, ...]) -> tuple[datetime, dict[str, Any]]:
    """The first instant of the out-of-sample part. A percentage is a share of the bars in the
    range (whole-number arithmetic), so a range wider than the stored data still splits the data.
    """
    start, end = as_utc(params.backtest.from_ts), as_utc(params.backtest.to_ts)
    if params.split_ts is not None:
        split = as_utc(params.split_ts)
        mode: dict[str, Any] = {"mode": "date", "percent": None}
    else:
        percent = _percent(params)
        split = bar_times[len(bar_times) * percent // 100]
        # Start the out-of-sample part on an IST day boundary so no session is cut in two,
        # unless that would leave the in-sample part without a bar.
        midnight = as_utc(IST.localize(datetime.combine(to_ist(split).date(), time.min)))
        if midnight > bar_times[0]:
            split = midnight
        mode = {"mode": "percent", "percent": percent}
    if not start < split < end:
        raise ValidationError(
            "the split must fall inside the range, after from_ts and before to_ts",
            details={"split_ts": split.isoformat()},
        )
    return split, mode


def _percent(params: SweepParams) -> int:
    percent = DEFAULT_SPLIT_PERCENT if params.split_percent is None else params.split_percent
    if isinstance(percent, bool) or not isinstance(percent, int):
        raise ValidationError("split_percent must be a whole number")
    if not MIN_SPLIT_PERCENT <= percent <= MAX_SPLIT_PERCENT:
        raise ValidationError(
            f"split_percent must be between {MIN_SPLIT_PERCENT} and {MAX_SPLIT_PERCENT}"
        )
    return percent


def _part(report: dict[str, Any]) -> dict[str, Any]:
    metrics = report["metrics"]
    return {
        **{name: metrics[name] for name in PART_METRICS},
        "trades": metrics["number_of_trades"],
        "result_sha256": canonical_sha256(report),
    }


def _refused(stage: str, reason: str) -> dict[str, str]:
    return {"stage": stage, "reason": reason[:MAX_REASON]}


def _run_row(
    index: int,
    combo: dict[str, Value],
    base_doc: dict[str, Any],
    in_sample: PreparedRun,
    out_of_sample: PreparedRun,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "index": index,
        "rank": None,
        "out_of_sample_rank": None,
        "params": dict(combo),
        "in_sample": None,
        "out_of_sample": None,
        "refused": None,
    }
    doc = copy.deepcopy(base_doc)
    for path, value in combo.items():
        container, key = _slot(doc, path)
        container[key] = value
    checked = validate_dsl(doc)
    if checked.dsl is None:
        text = "; ".join(f"{e.path}: {e.message}" for e in checked.errors)
        row["refused"] = _refused("validation", f"these values are not a valid strategy: {text}")
        return row
    variant = checked.dsl
    if (
        variant.context != in_sample.dsl.context
        or variant.option != in_sample.dsl.option
        or variant.premium_breakout != in_sample.dsl.premium_breakout
        or (variant.short_entry is None) != (in_sample.dsl.short_entry is None)
    ):  # cannot happen with the allowed paths; the loaded data would not fit the variant
        row["refused"] = _refused("validation", "a sweep cannot change the timeframe or the scope")
        return row
    parts: dict[str, dict[str, Any]] = {}
    for stage, prepared in (("in_sample", in_sample), ("out_of_sample", out_of_sample)):
        try:
            parts[stage] = _part(prepared.execute(variant).report)
        except BacktestRefused as exc:
            row["refused"] = _refused(stage, exc.message)
            return row
    row.update(parts)
    return row


def _rank(rows: list[dict[str, Any]], part: str, metric: str, field: str) -> None:
    """Rank the rows that ran, best first. A missing metric ranks after every value; ties keep
    grid order, so the ranking is the same on every run."""
    higher = RANK_METRICS[metric]

    def key(row: dict[str, Any]) -> tuple[int, Decimal, int]:
        value = row[part][metric]
        if value is None:
            return (1, Decimal(0), row["index"])
        return (0, -value if higher else value, row["index"])

    ran = sorted((r for r in rows if r["refused"] is None), key=key)
    for position, row in enumerate(ran, start=1):
        row[field] = position


def _warnings(
    rows: list[dict[str, Any]], metric: str, tried: int
) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    ranked = sorted((r for r in rows if r["rank"] is not None), key=lambda r: r["rank"])
    warnings: list[dict[str, str]] = []
    refused = tried - len(ranked)
    if refused:
        warnings.append(
            {
                "code": "COMBINATIONS_REFUSED",
                "message": f"{refused} of {tried} combinations could not run; see each row.",
            }
        )
    if not ranked:
        warnings.append({"code": "NOTHING_RAN", "message": "No combination could run."})
        return None, warnings
    best = ranked[0]
    inside, outside = best["in_sample"], best["out_of_sample"]
    if inside[metric] is None:
        warnings.append(
            {
                "code": "NO_IN_SAMPLE_RESULT",
                "message": (
                    f"No combination has a value for {metric} in-sample (usually no trades), "
                    "so the ranking means nothing."
                ),
            }
        )
    if outside["trades"] == 0:
        warnings.append(
            {
                "code": "OUT_OF_SAMPLE_NO_TRADES",
                "message": (
                    "The best in-sample combination made no trades out of sample, so it was "
                    "not tested on unseen data."
                ),
            }
        )
    elif outside["net_return"] < 0 <= inside["net_return"]:
        warnings.append(
            {
                "code": "OUT_OF_SAMPLE_LOSS",
                "message": (
                    "The best in-sample combination lost money out of sample. Its in-sample "
                    "result is likely overfitted to the past."
                ),
            }
        )
    in_value, out_value = inside[metric], outside[metric]
    if RANK_METRICS[metric] and in_value is not None and in_value > 0:
        if out_value is None or out_value < in_value * MUCH_WORSE_FRACTION:
            warnings.append(
                {
                    "code": "OUT_OF_SAMPLE_MUCH_WORSE",
                    "message": (
                        f"Out of sample, {metric} of the best in-sample combination is less "
                        "than half of its in-sample value."
                    ),
                }
            )
    if not RANK_METRICS[metric] and in_value is not None and out_value is not None:
        if out_value > in_value * 2 and out_value > 0:
            warnings.append(
                {
                    "code": "OUT_OF_SAMPLE_MUCH_WORSE",
                    "message": (
                        f"Out of sample, {metric} of the best in-sample combination is more "
                        "than twice its in-sample value."
                    ),
                }
            )
    if len(ranked) >= 4 and best["out_of_sample_rank"] > (len(ranked) + 1) // 2:
        warnings.append(
            {
                "code": "OUT_OF_SAMPLE_RANK_LOW",
                "message": (
                    f"The best in-sample combination ranks {best['out_of_sample_rank']} of "
                    f"{len(ranked)} out of sample: in-sample rank did not carry over."
                ),
            }
        )
    return best, warnings


def run_sweep(db: Session, user: User, params: SweepParams) -> BacktestSweep:
    if params.rank_by not in RANK_METRICS:
        raise ValidationError(
            "unknown ranking metric",
            details={"rank_by": params.rank_by, "known": sorted(RANK_METRICS)},
        )
    tried = _check_grid(params.parameters)
    base = params.backtest
    if base.to_ts <= base.from_ts:
        raise ValidationError("to_ts must be after from_ts")
    if params.split_ts is not None and params.split_percent is not None:
        raise ValidationError("send split_ts or split_percent, not both")
    _percent(params)

    version = _load_owned_version(db, user, base.strategy_version_id)
    base_doc: dict[str, Any] = version.dsl_json
    parameters = [
        {"path": p.path, "values": list(p.values), "stored_value": _stored(base_doc, p.path)}
        for p in params.parameters
    ]

    # The whole range is prepared once: it runs every check a plain backtest runs and gives the
    # bars a percentage split is counted on.
    whole = prepare_backtest(db, user, base)
    split, split_mode = _split(params, whole.bar_times)
    # In-sample holds bars that open before the split; out-of-sample holds the rest. The
    # out-of-sample part warms its indicators on earlier bars but fills nothing before the split.
    in_sample = prepare_backtest(
        db, user, replace(base, to_ts=split - timedelta(microseconds=1))
    )
    out_of_sample = prepare_backtest(db, user, replace(base, from_ts=split))
    if (in_sample.premium_source or {}).get("source") != (out_of_sample.premium_source or {}).get(
        "source"
    ):
        raise BacktestRefused(
            "real option premiums cover only one side of the split, so the two parts would use "
            "different premium sources; choose a range or split the stored premiums cover on "
            "both sides",
            details={
                "in_sample": in_sample.premium_source,
                "out_of_sample": out_of_sample.premium_source,
            },
        )
    paths = [p.path for p in params.parameters]
    rows = [
        _run_row(
            index, dict(zip(paths, values, strict=True)), base_doc, in_sample, out_of_sample
        )
        for index, values in enumerate(
            itertools.product(*(p.values for p in params.parameters)), start=1
        )
    ]
    _rank(rows, "in_sample", params.rank_by, "rank")
    _rank(rows, "out_of_sample", params.rank_by, "out_of_sample_rank")
    best, warnings = _warnings(rows, params.rank_by, tried)
    rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["index"]))

    instrument = in_sample.instrument

    def window(prepared: PreparedRun, start: datetime, end: datetime) -> dict[str, Any]:
        """`to_ts` of the in-sample part is exclusive: a bar that opens at the split is
        out-of-sample."""
        return {
            "from_ts": start,
            "to_ts": end,
            "bars": prepared.data_snapshot["bars_in_range"],
            "candles_sha256": prepared.data_snapshot["candles_sha256"],
        }

    result: dict[str, Any] = {
        "strategy_version_id": in_sample.version.id,
        "instrument_id": instrument.id,
        "symbol": instrument.symbol,
        "timeframe": in_sample.timeframe,
        # Where the bars of both halves came from; "synthetic" if either was generated.
        "instrument_data_source": next(
            (
                s
                for s in (in_sample.bar_source, out_of_sample.bar_source)
                if s in SYNTHETIC_SOURCES
            ),
            in_sample.bar_source,
        ),
        "premium_source": in_sample.premium_source,
        "config": {
            "from_ts": as_utc(base.from_ts),
            "to_ts": as_utc(base.to_ts),
            "initial_capital": money(base.initial_capital),
            "slippage_bps": base.slippage_bps,
            "cost_model": in_sample.cost_model_json,
            "contract_mode": base.contract_mode,
            "lots": base.lots,
            "fx": base.fx,
        },
        "split": {
            **split_mode,
            "split_ts": split,
            "in_sample": window(in_sample, as_utc(base.from_ts), split),
            "out_of_sample": window(out_of_sample, split, as_utc(base.to_ts)),
        },
        "parameters": parameters,
        "rank_by": params.rank_by,
        "higher_is_better": RANK_METRICS[params.rank_by],
        "combinations_tried": tried,
        "combinations_ranked": sum(1 for r in rows if r["rank"] is not None),
        "combinations_refused": sum(1 for r in rows if r["refused"] is not None),
        "limits": {
            "max_parameters": MAX_PARAMETERS,
            "max_values": MAX_VALUES,
            "max_combinations": MAX_COMBINATIONS,
        },
        "best_in_sample": (
            None if best is None else {"index": best["index"], "params": best["params"]}
        ),
        "warnings": warnings,
        "notes": [
            f"{tried} combinations were tried. The best of {tried} looks good in-sample partly "
            "by chance; judge it by the out-of-sample columns.",
            "Rank uses the in-sample part only. The out-of-sample part was not used to choose.",
            "No strategy version and no backtest run was saved for any combination.",
        ],
        "rows": rows,
    }
    sweep = BacktestSweep(
        user_id=user.id,
        strategy_version_id=in_sample.version.id,
        instrument_id=instrument.id,
        timeframe=in_sample.timeframe,
        from_ts=as_utc(base.from_ts),
        to_ts=as_utc(base.to_ts),
        split_ts=split,
        rank_by=params.rank_by,
        combinations=tried,
        result_json=_jsonable(result),
        result_sha256=canonical_sha256(result),
        finished_at=now_utc(),
    )
    db.add(sweep)
    db.commit()
    db.refresh(sweep)
    return sweep
