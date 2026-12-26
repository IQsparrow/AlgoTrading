"""Strategy DSL v1 (docs/06): strict Pydantic v2 models for a versioned, immutable rule set.

Rules are data, never code: a strategy is a JSON document that is parsed into these models.
Unknown keys are rejected (`extra="forbid"`). Money and numeric values are `Decimal`; floats
are refused.

Operands are either a reference string or a constant:
  - price source: "open" | "high" | "low" | "close" | "volume"
  - indicator output: "<indicator id>" (single-output indicators) or "<indicator id>.<column>"
    (MACD exposes "macd", "signal", "histogram")
  - constant: {"const": "50"}
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import time
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from app.data.timeframes import Timeframe

DSL_SCHEMA_VERSION = "1.0"
DSL_SCHEMA_VERSION_SHORTS = "1.1"
DSL_SCHEMA_VERSION_OPTIONS = "1.2"
DSL_SCHEMA_VERSION_TIME_EXIT = "1.3"
DSL_SCHEMA_VERSION_FX_SESSIONS = "1.4"
DSL_SCHEMA_VERSION_PARTIAL_MULTILEG = "1.5"  # partial exits and multi-leg options (D111)
DSL_SCHEMA_VERSION_SIGNAL_MODEL = "1.6"  # built-in signal models, MT5 bots only (D117)
DSL_SCHEMA_VERSION_ORDERFLOW = "1.7"  # order-flow conditions, OrderFlow only (D148)
DSL_SCHEMA_VERSION_PREMIUM_BREAKOUT = "1.8"  # option premium breakout, backtest only (D157)
VERSIONS_FROM_15 = ("1.5", "1.6", "1.7", "1.8")
MAX_STRIKE_OFFSET = 5
MAX_PARTIAL_STEPS = 3
MIN_OPTION_LEGS = 2
MAX_OPTION_LEGS = 4
MAX_LEG_RATIO = 10
MarketSession = Literal["sydney", "tokyo", "london", "new_york"]
MAX_GROUP_DEPTH = 4
MAX_CONDITIONS_PER_GROUP = 20
MAX_INDICATORS = 12

PRICE_SOURCES: tuple[str, ...] = ("open", "high", "low", "close", "volume")
RESERVED_IDS: frozenset[str] = frozenset(PRICE_SOURCES)

# Output columns each indicator type exposes. The first entry is the default column.
INDICATOR_OUTPUTS: dict[str, tuple[str, ...]] = {
    "EMA": ("value",),
    "SMA": ("value",),
    "RSI": ("value",),
    "ATR": ("value",),
    "VWAP": ("value",),
    "MACD": ("macd", "signal", "histogram"),
}


def split_reference(ref: str) -> tuple[str, str]:
    """Return (source, column). Price sources map to ("price", name)."""
    if ref in PRICE_SOURCES:
        return "price", ref
    if "." in ref:
        source, column = ref.split(".", 1)
        return source, column
    return ref, "value"


def _reject_float(value: object) -> object:
    if isinstance(value, float):
        raise ValueError("float is not allowed; pass a string or integer (Decimal money rule)")
    return value


DecimalValue = Annotated[Decimal, BeforeValidator(_reject_float)]
PositiveDecimal = Annotated[Decimal, BeforeValidator(_reject_float), Field(gt=0)]
HHMM = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Meta(StrictModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=500)] = ""


class SessionFilter(StrictModel):
    """Entries are allowed only when the IST bar open time is in [start, end). Exits are not
    filtered."""

    start: HHMM
    end: HHMM

    @model_validator(mode="after")
    def _start_before_end(self) -> SessionFilter:
        if time.fromisoformat(self.start) >= time.fromisoformat(self.end):
            raise ValueError("session start must be earlier than session end (same IST day)")
        return self


class Context(StrictModel):
    """`exit_time` (IST, v1.3): a held position is closed at the open of the first bar that starts
    at or after this time, and no entry is decided for a bar that starts at or after it."""

    timeframe: Timeframe
    session_filter: SessionFilter | None = None
    exit_time: HHMM | None = None
    # Forex only (v1.4): entries are decided only while one of these centres is in business
    # hours. Exits are not filtered.
    market_sessions: list[MarketSession] | None = Field(default=None, min_length=1, max_length=4)

    @model_validator(mode="after")
    def _sessions_unique(self) -> Context:
        if self.market_sessions is not None and len(set(self.market_sessions)) != len(
            self.market_sessions
        ):
            raise ValueError("market_sessions must not repeat a session")
        return self

    @model_validator(mode="after")
    def _exit_after_session_start(self) -> Context:
        if self.exit_time is not None and self.session_filter is not None:
            if time.fromisoformat(self.exit_time) <= time.fromisoformat(self.session_filter.start):
                raise ValueError("exit_time must be later than the session start")
        return self


class IndicatorSpec(StrictModel):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
    type: Literal["EMA", "SMA", "RSI", "ATR", "MACD", "VWAP"]
    params: dict[str, Annotated[int, Field(strict=True)]] = Field(default_factory=dict)


class Const(StrictModel):
    const: DecimalValue


Operand = str | Const
CompareOp = Literal[">", ">=", "<", "<=", "=="]


class Compare(StrictModel):
    type: Literal["compare"]
    left: Operand
    op: CompareOp
    right: Operand


class Crossover(StrictModel):
    """True on the bar where `left` crosses `right` in `direction` (compares bar t with bar t-1)."""

    type: Literal["crossover"]
    left: Operand
    right: Operand
    direction: Literal["above", "below"]


class Group(StrictModel):
    type: Literal["group"] = "group"
    op: Literal["AND", "OR"]
    conditions: list[Condition] = Field(min_length=1, max_length=MAX_CONDITIONS_PER_GROUP)


class OrderFlow(StrictModel):
    """v1.7: a figure of the order flow at the end of a bar, compared with a number, or a yes or no
    one (without `op` and `value`). `app/strategies/orderflow.py` lists the metrics."""

    type: Literal["orderflow"]
    metric: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z_]{0,39}$")]
    params: dict[str, Annotated[int, Field(strict=True)] | str] = Field(default_factory=dict)
    op: CompareOp | None = None
    value: DecimalValue | None = None

    @property
    def key(self) -> str:
        """The same for two conditions that read the same figure."""
        return f"{self.metric} {json.dumps(self.params, sort_keys=True)}"


Condition = Annotated[Compare | Crossover | OrderFlow | Group, Field(discriminator="type")]
Group.model_rebuild()


class PositionSizing(StrictModel):
    method: Literal["fixed_qty", "percent_capital", "risk_per_trade"]
    value: PositiveDecimal


class StopLoss(StrictModel):
    method: Literal["percent", "atr", "points"]
    value: PositiveDecimal


class Target(StrictModel):
    method: Literal["percent", "atr", "points", "rr"]
    value: PositiveDecimal


class TrailingStop(StrictModel):
    enabled: bool = False
    method: Literal["percent", "atr"] | None = None
    value: PositiveDecimal | None = None

    @model_validator(mode="after")
    def _enabled_needs_settings(self) -> TrailingStop:
        if self.enabled and (self.method is None or self.value is None):
            raise ValueError("an enabled trailing stop needs method and value")
        return self


class PartialExitStep(StrictModel):
    """Close `close_percent` of the ORIGINAL quantity once the trade has moved `value` in its
    favour, measured like a target (docs/28)."""

    method: Literal["percent", "atr", "points", "rr"]
    value: PositiveDecimal
    close_percent: Annotated[Decimal, BeforeValidator(_reject_float), Field(gt=0, lt=100)]


class PartialExits(StrictModel):
    """v1.5, backtest only. Steps are listed nearest first. What the steps leave open exits
    through the target, the stop, the trailing stop, the time exit or the exit rules."""

    steps: list[PartialExitStep] = Field(min_length=1, max_length=MAX_PARTIAL_STEPS)
    move_stop_to_entry: bool = False


class Risk(StrictModel):
    """Position sizing and a stop are mandatory; the deterministic risk engine enforces them
    (docs/08)."""

    position_sizing: PositionSizing
    stop_loss: StopLoss
    target: Target | None = None
    trailing_stop: TrailingStop = Field(default_factory=TrailingStop)
    max_risk_per_trade: PositiveDecimal | None = None
    max_daily_loss: PositiveDecimal | None = None
    partial_exits: PartialExits | None = None


class OptionSelector(StrictModel):
    """Strike and expiry are resolved from the decision bar, not stored as a contract id."""

    right: Literal["CE", "PE"]
    moneyness: str
    expiry: Literal["CURRENT_WEEK", "NEXT_WEEK", "CURRENT_MONTH"]

    @model_validator(mode="after")
    def _moneyness(self) -> OptionSelector:
        from app.options.selection import parse_moneyness

        parse_moneyness(self.moneyness)
        return self


class PremiumRise(StrictModel):
    """How far a premium must rise above its reference: points of premium, or percent of it."""

    method: Literal["points", "percent"]
    value: PositiveDecimal


class PremiumBreakout(StrictModel):
    """v1.8 (D157): buy the option whose premium rises first.

    Each IST day the strike is fixed from the index close of the reference bar (the first bar that
    ends at or after `reference_time`), and the premium of each watched side at that close is its
    reference. On a later bar's close, a side whose premium is `rise` above its reference is bought
    at the next bar's open. One entry a day. `strike_offset` counts strikes out of the money
    (negative: in the money) for both sides. `entry` and `exit` stay in the document and are
    ignored. Indian backtest only."""

    reference_time: HHMM
    rise: PremiumRise
    strike_offset: Annotated[
        int, Field(strict=True, ge=-MAX_STRIKE_OFFSET, le=MAX_STRIKE_OFFSET)
    ] = 0
    expiry: Literal["CURRENT_WEEK", "NEXT_WEEK", "CURRENT_MONTH"]
    sides: Literal["both", "CE", "PE"] = "both"


class OptionLeg(StrictModel):
    """One leg of a multi-leg option position (v1.5, backtest only). Strike and expiry use the
    single selector's vocabulary; `ratio` is a whole number of lots per lot of the structure."""

    action: Literal["BUY", "SELL"]
    right: Literal["CE", "PE"]
    moneyness: str
    expiry: Literal["CURRENT_WEEK", "NEXT_WEEK", "CURRENT_MONTH"]
    ratio: Annotated[int, Field(strict=True, ge=1, le=MAX_LEG_RATIO)] = 1

    @model_validator(mode="after")
    def _moneyness(self) -> OptionLeg:
        from app.options.selection import parse_moneyness

        parse_moneyness(self.moneyness)
        return self


class SignalModel(StrictModel):
    """A built-in signal model with parameters (docs/29 section 14). No code is stored: the model
    is named, and its rules live in the app. Only MT5 bots run it."""

    type: Literal["trendline_breaker"]
    swing_length: Annotated[int, Field(strict=True, ge=1, le=100)] = 5
    retest_bars: Annotated[int, Field(strict=True, ge=1, le=1000)] = 20
    direction: Literal["both", "long", "short"] = "both"
    stop_buffer_ticks: Annotated[int, Field(strict=True, ge=0, le=100_000)] = 0
    risk_reward: PositiveDecimal = Decimal("2")
    max_bars_in_trade: Annotated[int, Field(strict=True, ge=0, le=100_000)] = 0
    # Live trading: a market order when the retest bar closes, or a limit order resting at the line.
    entry_mode: Literal["close", "limit_at_line"] = "close"
    # The target from the fill price, or the model's own target price (measured from the line).
    target_basis: Literal["fill", "line"] = "fill"
    # Skip a "close" entry when the close is further from the line than this many stop distances.
    max_chase: PositiveDecimal | None = None

    @model_validator(mode="after")
    def _bounds(self) -> SignalModel:
        if self.risk_reward > 100:
            raise ValueError("risk_reward must be at most 100")
        return self


class StrategyDSL(StrictModel):
    """v1.0 is long-only. v1.1 adds shorts. v1.2 adds an option selector. v1.3 adds a time exit
    (and may use shorts and the option selector). v1.4 adds Forex market sessions (and may use
    everything before it). v1.5 adds partial exits and a list of option legs, for the Indian
    backtest only (docs/28). v1.6 adds built-in signal models. v1.7 adds order-flow conditions.
    v1.8 adds the option premium breakout. Older documents stay valid."""

    dsl_schema_version: Literal["1.0", "1.1", "1.2", "1.3", "1.4", "1.5", "1.6", "1.7", "1.8"]
    meta: Meta
    context: Context
    indicators: list[IndicatorSpec] = Field(default_factory=list, max_length=MAX_INDICATORS)
    entry: Group
    exit: Group
    short_entry: Group | None = None
    short_exit: Group | None = None
    option: OptionSelector | None = None
    options: list[OptionLeg] | None = Field(
        default=None, min_length=MIN_OPTION_LEGS, max_length=MAX_OPTION_LEGS
    )
    risk: Risk
    # v1.6: a built-in signal model decides entries, stops and targets. `entry` and `exit` stay in
    # the document (the format needs them) and are ignored while a model is set.
    signal_model: SignalModel | None = None
    # v1.8: the premium of an option decides the entry. `entry` and `exit` are ignored while set.
    premium_breakout: PremiumBreakout | None = None

    @model_serializer(mode="wrap")
    def _older_documents_unchanged(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """A document without the 1.8 block is written exactly as before 1.8, so an older
        document keeps the same stored form."""
        data: dict[str, Any] = handler(self)
        if data.get("premium_breakout") is None:
            data.pop("premium_breakout", None)
        return data

    @model_validator(mode="after")
    def _version_features(self) -> StrategyDSL:
        has_short = self.short_entry is not None or self.short_exit is not None
        if self.dsl_schema_version == "1.0" and has_short:
            raise ValueError(
                "ENTER_SHORT requires dsl_schema_version 1.1; 1.0 strategies stay long-only"
            )
        if (self.short_entry is None) != (self.short_exit is None):
            raise ValueError("short_entry and short_exit must both be set")
        if self.option is not None and self.dsl_schema_version not in (
            "1.2",
            "1.3",
            "1.4",
            "1.5",
            "1.6",
            "1.7",
            "1.8",
        ):
            raise ValueError(
                "option selector requires dsl_schema_version 1.2; stored 1.0 and 1.1 documents "
                "stay unchanged"
            )
        if self.context.exit_time is not None and self.dsl_schema_version not in (
            "1.3",
            "1.4",
            "1.5",
            "1.6",
            "1.7",
            "1.8",
        ):
            raise ValueError("exit_time requires dsl_schema_version 1.3")
        if self.context.market_sessions is not None and self.dsl_schema_version not in (
            "1.4",
            "1.5",
            "1.6",
            "1.7",
            "1.8",
        ):
            raise ValueError("market_sessions requires dsl_schema_version 1.4")
        if self.dsl_schema_version not in VERSIONS_FROM_15:
            if self.risk.partial_exits is not None:
                raise ValueError("risk.partial_exits requires dsl_schema_version 1.5")
            if self.options is not None:
                raise ValueError("options (multi-leg) requires dsl_schema_version 1.5")
        if self.signal_model is not None and self.dsl_schema_version != (
            DSL_SCHEMA_VERSION_SIGNAL_MODEL
        ):
            raise ValueError("signal_model requires dsl_schema_version 1.6")
        if self.premium_breakout is not None and self.dsl_schema_version != (
            DSL_SCHEMA_VERSION_PREMIUM_BREAKOUT
        ):
            raise ValueError("premium_breakout requires dsl_schema_version 1.8")
        groups = (self.entry, self.exit, self.short_entry, self.short_exit)
        if self.dsl_schema_version != DSL_SCHEMA_VERSION_ORDERFLOW and any(
            isinstance(cond, OrderFlow) for group in groups if group for cond in _leaves(group)
        ):
            raise ValueError("order-flow conditions require dsl_schema_version 1.7")
        return self


def _leaves(group: Group) -> Iterator[Compare | Crossover | OrderFlow]:
    for cond in group.conditions:
        if isinstance(cond, Group):
            yield from _leaves(cond)
        else:
            yield cond
