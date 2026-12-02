"""AI-1: a trading idea in plain words → a draft strategy document (D94, docs/09 section 5).

The model's answer is only a proposal. It is parsed, then checked by the same `validate_dsl` a
human's document goes through; validator errors are sent back for a limited number of repair
turns. Nothing is saved here: the owner reviews the draft and saves it as a version themself.
"""

from __future__ import annotations

import json
import re
from typing import Any, get_args

from sqlalchemy.orm import Session

from app.ai import service
from app.ai.contract import AIMessage, Usage
from app.core.errors import ValidationError
from app.data.timeframes import Timeframe
from app.db.models import User
from app.indicators.registry import DEFAULTS, MAX_PERIOD
from app.strategies.dsl import (
    INDICATOR_OUTPUTS,
    MAX_CONDITIONS_PER_GROUP,
    MAX_GROUP_DEPTH,
    MAX_INDICATORS,
    PRICE_SOURCES,
)
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl

USE_CASE = "strategy_draft"
MAX_ATTEMPTS = 3
MAX_IDEA_CHARS = 4000
SEGMENTS = ("EQ", "IDX", "FUT", "OPT")
_JSON_TAG = re.compile(r"<strategy_json>(.*?)</strategy_json>", re.DOTALL)
_NOTES_TAG = re.compile(r"<notes>(.*?)</notes>", re.DOTALL)
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def dsl_reference() -> str:
    """The format description, built from the code's own constants so it cannot drift."""
    # Strategy rules know only the indicators in INDICATOR_OUTPUTS; chart-only ones are left out.
    indicators = "\n".join(
        f"  - {name}: params {json.dumps(params) if params else '{} (none)'}; "
        f"outputs {', '.join(INDICATOR_OUTPUTS[name])}"
        for name, params in DEFAULTS.items()
        if name in INDICATOR_OUTPUTS
    )
    return f"""Top-level keys (no others are accepted):
- dsl_schema_version: "1.0" long-only; "1.1" when short_entry/short_exit are used; "1.2" when
  "option" is used; "1.3" when context.exit_time is used (1.3 may also use shorts and "option").
- meta: {{"name": 1-120 chars, "description": up to 500 chars}}
- context: {{"timeframe": one of {", ".join(get_args(Timeframe))}, "session_filter": optional
  {{"start": "HH:MM", "end": "HH:MM"}} in IST, start before end; it limits entries only,
  "exit_time": optional "HH:MM" in IST (version 1.3): a held position is closed at the first bar
  that starts at or after it, and no entry is taken from then on that day}}
- indicators: up to {MAX_INDICATORS} of {{"id": lowercase letters/digits/underscore starting with
  a letter, "type": ..., "params": {{...integers...}}}}. Types, default params, outputs:
{indicators}
  Periods are integers from 1 to {MAX_PERIOD}. MACD needs fast < slow.
- entry, exit: a group {{"type": "group", "op": "AND" | "OR", "conditions": [...]}} with 1 to
  {MAX_CONDITIONS_PER_GROUP} conditions; groups nest up to {MAX_GROUP_DEPTH} levels. A condition
  is one of:
    {{"type": "compare", "left": operand, "op": ">" | ">=" | "<" | "<=" | "==", "right": operand}}
    {{"type": "crossover", "left": operand, "right": operand, "direction": "above" | "below"}}
    a nested group
  An operand is a price source ({", ".join(PRICE_SOURCES)}), an indicator id (or "id.output" for
  an indicator with several outputs, e.g. "macd1.signal"), or a constant {{"const": "50"}}.
- short_entry, short_exit: optional groups, always set together (version 1.1 or 1.2).
- option: optional {{"right": "CE" | "PE", "moneyness": "ATM" | "ATM+n" | "ATM-n",
  "expiry": "CURRENT_WEEK" | "NEXT_WEEK" | "CURRENT_MONTH"}} (version 1.2). The rules are then
  evaluated on the underlying index and the option is the traded contract. With an option, the
  stop must use method "percent" and the target "percent" or "rr".
- risk (required): {{"position_sizing": {{"method": "fixed_qty" | "percent_capital" |
  "risk_per_trade", "value": positive}}, "stop_loss": {{"method": "percent" | "atr" | "points",
  "value": positive}}, "target": optional {{"method": "percent" | "atr" | "points" | "rr",
  "value": positive}}, "trailing_stop": {{"enabled": false}} or {{"enabled": true, "method":
  "percent" | "atr", "value": positive}}, "max_risk_per_trade": optional, "max_daily_loss":
  optional}}. A trailing stop follows the best price since entry at that distance and only moves
  toward the price; an ATR trail needs an ATR indicator and is not allowed with "option".
Numbers that are money, prices, percentages or constants are written as strings ("1.5"), never
as bare decimals. Indicator params are bare integers."""


def examples() -> str:
    """The built-in templates as worked examples of the format."""
    return "\n\n".join(
        f"<example name=\"{t['name']}\">\n{t['description']}\n"
        f"{json.dumps(t['dsl_json'], indent=2)}\n</example>"
        for t in list_templates()
        if t["category"] != "signals"  # that one has no real rules, so it is no model to follow
    )


def system_prompt() -> str:
    return f"""You help the owner of a personal trading-research platform for the Indian market \
(NSE equities, index futures and index options) turn a trading idea written in plain words into \
a strategy document for the platform's rule engine.

How your answer is used: it is parsed as JSON and checked by a strict validator. If it passes, \
the owner sees it as a draft, reviews it, backtests it on historical data, and decides whether to \
keep it. Nothing is traded from your answer, and the platform is paper trading only. Because the \
owner will judge the idea by its backtest, the most useful draft is one that expresses their \
idea faithfully, not one that is tuned to look profitable.

Signals are evaluated once per bar, at the bar's close, and orders fill at the next bar's open. \
Intraday equity positions are squared off at the end of each day.

<format>
{dsl_reference()}
</format>

<examples>
{examples()}
</examples>

Guidelines:
- Use only what the format offers. If the idea needs something it cannot express (another \
indicator, several option legs, a partial exit), write the closest valid \
strategy and say plainly in the notes what was left out or approximated.
- When the idea leaves something open (period lengths, stop size, position size), choose a \
common, conservative value and list each such assumption in the notes so the owner can change it.
- A stop loss and position sizing are always required; the risk engine depends on them.
- Give the strategy a short descriptive name and a one-sentence description.

Answer in exactly this shape, with nothing outside the two tags:
<strategy_json>
the complete JSON document
</strategy_json>
<notes>
short plain-language notes for the owner: what the strategy does, each assumption you made, and \
anything from the idea that the format could not express
</notes>"""


def _user_prompt(idea: str, timeframe: str | None, segment: str | None) -> str:
    hints = []
    if timeframe:
        hints.append(f"Preferred timeframe: {timeframe}.")
    if segment:
        hints.append(
            {
                "EQ": "It will run on an NSE equity (intraday).",
                "IDX": "It will run on an index.",
                "FUT": "It will run on an index or stock future.",
                "OPT": "It should trade an index option (use the option selector).",
            }[segment]
        )
    hint_text = ("\n" + " ".join(hints)) if hints else ""
    return f"<idea>\n{idea}\n</idea>{hint_text}"


def extract(text: str) -> tuple[Any | None, str, str]:
    """(parsed document or None, notes, problem). Decimals are kept as strings, never floats."""
    notes_match = _NOTES_TAG.search(text)
    notes = notes_match.group(1).strip() if notes_match else ""
    match = _JSON_TAG.search(text)
    if match is None:
        return None, notes, "the answer has no <strategy_json> block"
    raw = _FENCE.sub("", match.group(1).strip()).strip()
    try:
        return json.loads(raw, parse_float=str), notes, ""
    except ValueError as exc:
        return None, notes, f"the <strategy_json> block is not valid JSON: {exc}"


def _repair_prompt(problems: list[str], keep: str) -> str:
    listed = "\n".join(f"- {p}" for p in problems[:30])
    return (
        "The validator rejected that document:\n"
        f"<errors>\n{listed}\n</errors>\n"
        f"Correct these and send the complete document again in the same two-tag shape. Keep "
        f"{keep}; change only what the errors require, and update the notes if an assumption "
        "changed."
    )


def draft_strategy(
    db: Session,
    user: User,
    *,
    idea: str,
    timeframe: str | None = None,
    segment: str | None = None,
) -> dict[str, Any]:
    idea = idea.strip()
    if not idea:
        raise ValidationError("describe the trading idea first")
    if len(idea) > MAX_IDEA_CHARS:
        raise ValidationError(f"the idea is too long (limit {MAX_IDEA_CHARS} characters)")
    if timeframe is not None and timeframe not in get_args(Timeframe):
        raise ValidationError(f"unknown timeframe {timeframe}")
    if segment is not None and segment not in SEGMENTS:
        raise ValidationError(f"segment must be one of {', '.join(SEGMENTS)}")

    return draft_loop(
        db, user, system=system_prompt(), prompt=_user_prompt(idea, timeframe, segment)
    )


def draft_loop(
    db: Session, user: User, *, system: str, prompt: str, keep: str = "the owner's idea"
) -> dict[str, Any]:
    """Ask for a document, validate it, and send validator errors back for a limited number of
    repair turns. Shared by the idea draft and the bot-text analyser (D109). `keep` names what a
    repair must stay faithful to."""
    messages: list[AIMessage] = [AIMessage("user", prompt)]
    usage = Usage()
    document: Any | None = None
    notes = ""
    errors: list[dict[str, str]] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = service.run(
            db, user, use_case=USE_CASE, system=system, messages=tuple(messages), effort="high"
        )
        usage.add(response)
        if response.refused:
            return _result(False, None, [], "", attempt, usage, refused=True)
        document, notes, problem = extract(response.text)
        if problem:
            errors = [{"path": "root", "message": problem}]
            if response.truncated:
                errors.append({"path": "root", "message": "the answer was cut off at the limit"})
        else:
            result = validate_dsl(document)
            if result.valid:
                return _result(True, document, [], notes, attempt, usage)
            errors = [{"path": e.path, "message": e.message} for e in result.errors]
        messages.append(AIMessage("assistant", response.text))
        messages.append(
            AIMessage(
                "user", _repair_prompt([f"{e['path']}: {e['message']}" for e in errors], keep)
            )
        )
    return _result(False, document, errors, notes, MAX_ATTEMPTS, usage)


def _result(
    valid: bool,
    document: Any | None,
    errors: list[dict[str, str]],
    notes: str,
    attempts: int,
    usage: Usage,
    *,
    refused: bool = False,
) -> dict[str, Any]:
    return {
        "valid": valid,
        "dsl_json": document,
        "errors": errors,
        "notes": notes,
        "attempts": attempts,
        "refused": refused,
        "saved": False,  # the owner saves a draft themself, through the strategies API
        "usage": usage.to_dict(),
    }
