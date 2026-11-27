"""AI-2: explain a stored backtest in plain words (D94, docs/09 section 5).

Read-only. The model sees only facts taken from the stored run. Every number in its answer is
checked against those facts; numbers that are not in them are returned as `unverified_numbers`
so the screen can warn the owner.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from app.ai import service
from app.ai.contract import AIMessage, Usage
from app.core.errors import NotFoundError, ValidationError
from app.db.models import BacktestRun, Instrument, StrategyVersion, User

USE_CASE = "explain_backtest"
MAX_TRADES = 60
MAX_QUESTION_CHARS = 1000
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w])")
_DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\b\d{1,2}:\d{2}(?::\d{2})?\b"
)
_ALWAYS_OK = {Decimal(n) for n in range(0, 11)} | {Decimal(100)}

SYSTEM = """You explain backtest results to the owner of a personal trading-research platform \
for the Indian market. The owner built the strategy and wants to understand what the test shows \
before deciding what to try next. They are not a statistician: use plain words and short \
sentences, and explain a term the first time you use it.

You are given the facts of one stored backtest as JSON: its settings, the strategy rules, the \
metrics, the itemized costs, and the trades. Base everything on these facts.

Because the owner will act on what you say, accuracy matters more than polish:
- Quote a number only if it appears in the facts, exactly as written there. Do not compute new \
figures (no new percentages, averages, ratios or sums); if a figure would help and is not in the \
facts, say that it is not available.
- If the data source is SYNTHETIC, say so early: the result shows how the rules behave on \
generated prices, not what would have happened in the market.
- When the number of trades is small, say that the result is not statistically meaningful.
- Costs are estimates from a cost model whose rates still need review; mention this when costs \
matter to the conclusion.
- Do not predict future performance and do not recommend trading real money. You can suggest \
what to test next (a longer period, another instrument, a changed rule) and why.

Write for reading on a screen: a two- or three-sentence summary first, then what drove the \
result (which trades, costs, exits), then what the test cannot tell them, then one to three \
concrete next tests. Plain paragraphs and short lists; no tables."""


def _trade_stats(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts the model may quote, computed here so they are facts, not model arithmetic."""
    wins = losses = flat = 0
    reasons: dict[str, int] = {}
    for trade in trades:
        try:
            pnl = Decimal(str(trade.get("net_pnl", "0")))
        except InvalidOperation:
            pnl = Decimal(0)
        if pnl > 0:
            wins += 1
        elif pnl < 0:
            losses += 1
        else:
            flat += 1
        reason = str(trade.get("exit_reason", "unknown"))
        reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "trade_count": len(trades),
        "winning_trades": wins,
        "losing_trades": losses,
        "flat_trades": flat,
        "exits_by_reason": reasons,
    }


def build_facts(db: Session, run: BacktestRun) -> dict[str, Any]:
    report = run.report_json or {}
    trades = list(report.get("trades", []))
    instrument = db.get(Instrument, run.instrument_id)
    version = db.get(StrategyVersion, run.strategy_version_id)
    return {
        "instrument": None
        if instrument is None
        else {
            "symbol": instrument.symbol,
            "segment": instrument.segment,
            "data_source": getattr(instrument, "data_source", None),
        },
        "timeframe": run.timeframe,
        "from": run.from_ts.isoformat(),
        "to": run.to_ts.isoformat(),
        "settings": report.get("config", {}),
        "strategy_rules": None if version is None else version.dsl_json,
        "cost_model": report.get("cost_model", {}),
        "costs_itemized": report.get("costs_itemized", {}),
        "metrics": report.get("metrics", {}),
        "trade_stats": _trade_stats(trades),
        "trades": trades[:MAX_TRADES],
        "trades_omitted": max(0, len(trades) - MAX_TRADES),
        "skipped_signals": len(report.get("skipped", [])),
        "data_snapshot": report.get("data_snapshot", {}),
    }


def _to_decimal(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", ""))
    except InvalidOperation:
        return None


def _numbers_in(text: str) -> list[tuple[str, Decimal]]:
    stripped = _DATE_TIME.sub(" ", text)
    found = []
    for match in _NUMBER.finditer(stripped):
        value = _to_decimal(match.group(0))
        if value is not None:
            found.append((match.group(0), value))
    return found


def fact_numbers(facts: dict[str, Any]) -> set[Decimal]:
    """Every number in the facts, plus the same value without its sign and rounded to 0, 1 and
    2 places, so "about 12.35" matches a stored 12.345678."""
    values: set[Decimal] = set()
    for _, value in _numbers_in(json.dumps(facts, default=str)):
        for candidate in (value, abs(value)):
            values.add(candidate)
            for places in ("1", "0.1", "0.01"):
                values.add(candidate.quantize(Decimal(places)))
    return values


def unverified_numbers(answer: str, facts: dict[str, Any]) -> list[str]:
    known = fact_numbers(facts) | _ALWAYS_OK
    out: list[str] = []
    for shown, value in _numbers_in(answer):
        if value not in known and abs(value) not in known and shown not in out:
            out.append(shown)
    return out


def explain_backtest(
    db: Session, user: User, *, run_id: str, question: str | None = None
) -> dict[str, Any]:
    run = db.get(BacktestRun, run_id)
    if run is None or run.user_id != user.id:
        raise NotFoundError("backtest run not found", details={"run_id": run_id})
    question = (question or "").strip()
    if len(question) > MAX_QUESTION_CHARS:
        raise ValidationError(f"the question is too long (limit {MAX_QUESTION_CHARS} characters)")
    facts = build_facts(db, run)
    ask = question or "Explain what this backtest shows."
    prompt = (
        f"<backtest_facts>\n{json.dumps(facts, default=str, indent=1)}\n</backtest_facts>\n\n"
        f"<question>\n{ask}\n</question>"
    )
    usage = Usage()
    response = service.run(
        db,
        user,
        use_case=USE_CASE,
        system=SYSTEM,
        messages=(AIMessage("user", prompt),),
        effort="medium",
        max_tokens=8000,
    )
    usage.add(response)
    return {
        "run_id": run.id,
        "text": "" if response.refused else response.text.strip(),
        "refused": response.refused,
        "truncated": response.truncated,
        "unverified_numbers": [] if response.refused else unverified_numbers(response.text, facts),
        "trades_omitted": facts["trades_omitted"],
        "usage": usage.to_dict(),
    }
