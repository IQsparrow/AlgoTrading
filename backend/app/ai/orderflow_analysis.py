"""AI-3: the order flow in plain words (OF-1101, docs/orderflow/API_DESIGN.md).

The model reads one small table of figures the app has counted and answers in a fixed shape. The
app checks the answer before anyone sees it: every number and time must stand in the table, every
piece of evidence must name the figures it rests on, and words that claim to know who is trading,
what is hidden or what comes next are refused. An answer that still fails after one repair is not
shown. Where the data comes from and how whole it is are said by the app, not by the model.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic import ValidationError as ShapeError
from sqlalchemy.orm import Session

from app.ai import service
from app.ai.contract import AIMessage, Usage
from app.db.models import User
from app.orderflow.summary import Fact

USE_CASE = "orderflow_analysis"
MAX_ATTEMPTS = 2
MAX_QUESTION_CHARS = 500
DEFAULT_QUESTION = "What does the order flow show now, and what speaks against that reading?"

_TAG = re.compile(r"<analysis_json>(.*?)</analysis_json>", re.DOTALL)
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")
_NUMBER = re.compile(r"(?:(?<![\w.,)])[-\u2212])?\d+(?:,\d{2,3})*(?:\.\d+)?")
_SCALED = re.compile(r"\d\s?(?:k|K|M|mn|bn|thousand|million|billion)\b")
# Aggregated public data can prove none of this, so an answer may not even mention it.
_CLAIMS = re.compile(
    r"institution\w*|smart money|whales?\b|spoof\w*|iceberg\w*|hidden (?:order|liquidity|size)\w*"
    r"|market makers?\b|guarantee\w*|certain to|bound to|sure to"
    r"|will (?:likely |probably |then |now |soon )?(?:rise|fall|go|move|break|reach|drop|climb"
    r"|continue|bounce|reverse|rally|hold|increase|decrease|decline)\b"
    r"|\b(?:go|going|enter|open|take) (?:a )?(?:long|short)\b|\b(?:buy|sell) (?:now|here|at)\b"
    r"|you (?:should|could|can|may want to) (?:buy|sell|trade)|take[- ]profit|stop[- ]loss",
    re.IGNORECASE,
)

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=900)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    text: Text
    facts: list[str] = Field(min_length=1, max_length=6)


class Analysis(_Strict):
    observation: Text
    supporting_evidence: list[Evidence] = Field(min_length=1, max_length=6)
    conflicting_evidence: list[Evidence] = Field(max_length=6)
    uncertainty: Text
    possible_interpretation: Text
    research_ideas: list[Text] = Field(max_length=3)


_ABOUT_FLOW = """You explain the order flow of a gold perpetual futures contract to the owner of a \
personal research platform. They want to understand what happened, not to be told what to do. Use \
plain words and short sentences, and explain a term the first time you use it.

You get a small table of figures that the platform counted from public trades and the public order \
book, up to the end of the last finished bar. Each figure has an id, a label and a value. A figure \
with "not_known" could not be proven; say so if it matters, and never use it as evidence.

What the figures mean: delta is what aggressive buyers bought minus what aggressive sellers sold, \
and CVD is its running sum. A wall is a resting quantity that stands out; it can be taken by \
trades or withdrawn. A price gap is a space a bar jumped over. POC is the price row that traded \
most, the value area holds 70 % of the volume, VWAP is the average price by volume."""

_RULES = """\
Your answer is checked by a program before anyone sees it, and it is thrown away if it breaks one \
of these rules:
- Write a number or a time only if it stands in the table, exactly as written there. Do not \
round, add, subtract, compare as a percentage or count things yourself. Write figures as digits.
- Every piece of evidence names the ids of the figures it uses in "facts". A number in its text \
must come from those figures. Do not write ids in any text.
- Public data does not show who trades, why an order was placed or taken away, or what is not \
displayed. Do not write about kinds of traders, manipulation or concealed orders, not even to say \
that you cannot know.
- Do not say what the price is going to do. Do not tell the reader to trade, where to get in or \
out, or which side to take, even if the question asks for it; describe what the figures show \
instead."""

_CONFLICTS_FLOW = """\
Look for figures that disagree with each other, such as a price that rose while more was sold, or \
an order book that leans one way while trades go the other. They belong in conflicting_evidence. \
If you find none, leave that list empty and say in uncertainty what you looked for. If the table \
holds the reader's strategy, explain which of its rules are met or not met, and why."""

_SHAPE = """\
Answer with one JSON object inside <analysis_json></analysis_json> tags and nothing else:
{"observation": "two or three sentences: what the figures show",
 "supporting_evidence": [{"text": "...", "facts": ["id", "id"]}],
 "conflicting_evidence": [{"text": "...", "facts": ["id"]}],
 "uncertainty": "what is missing or weak in these data and in this reading",
 "possible_interpretation": "one careful way to read it, as an idea to examine",
 "research_ideas": ["up to three things to look at or test next on recorded data"]}"""

_ABOUT_TRADES = """You review finished paper trades of one strategy on a gold perpetual futures \
contract, for the owner of a personal research platform. No money was at stake. They want to \
understand where the result came from, not to be told what to do. Use plain words and short \
sentences, and explain a term the first time you use it.

You get a small table of figures that the platform counted. Each figure has an id, a label and a \
value. A figure with "not_known" could not be worked out; say so if it matters, and never use it \
as evidence.

What the figures mean: the result before costs already contains the spread and the slippage, \
which are also listed alone. Fees and funding are taken off to give the net result. Write \
"stopped out" for a trade that ended at its protective level and "target reached" for one that \
ended at its goal."""

_CONFLICTS_TRADES = """Look for figures that disagree with each other, such as many small gains \
beside a few large losses, or a result that costs explain. They belong in conflicting_evidence. If \
you find none, leave that list empty and say in uncertainty what you looked for. Say in \
uncertainty how few trades there are and what that means; a handful of trades proves nothing about \
a strategy."""

SYSTEM = "\n\n".join((_ABOUT_FLOW, _RULES, _CONFLICTS_FLOW, _SHAPE))
REVIEW = "\n\n".join((_ABOUT_TRADES, _RULES, _CONFLICTS_TRADES, _SHAPE))
REVIEW_QUESTION = "Where did this result come from, and what in these trades is worth testing next?"


def prompt(facts: Sequence[Fact], about: Mapping[str, str], question: str) -> str:
    rows = [
        {"id": f.id, "group": f.group, "label": f.label}
        | ({"not_known": f.why} if f.value is None else {"value": f.value})
        for f in facts
    ]
    table = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
    return (
        f"<data>\n{json.dumps(dict(about), ensure_ascii=False)}\n</data>\n\n"
        f"<figures>\n{table}\n</figures>\n\n<question>\n{question}\n</question>"
    )


def _numbers(text: str) -> list[tuple[str, Decimal]]:
    found = []
    for match in _NUMBER.finditer(_TIME.sub(" ", text)):
        shown = match.group(0)
        found.append((shown, Decimal(shown.replace(",", "").replace("\u2212", "-"))))
    return found


class _Known:
    """The numbers and times that may be written. Without its sign a number is known too: "5 more
    sold" says the same as -5."""

    def __init__(self, texts: Iterable[str]) -> None:
        self.numbers: set[Decimal] = set()
        self.times: set[str] = set()
        for text in texts:
            self.times.update(_TIME.findall(text))
            for _, value in _numbers(text):
                self.numbers |= {value, abs(value)}

    def unknown(self, text: str) -> list[str]:
        wrong = [t for t in _TIME.findall(text) if t not in self.times]
        wrong += [shown for shown, value in _numbers(text) if value not in self.numbers]
        wrong += [m.group(0) for m in _SCALED.finditer(_TIME.sub(" ", text))]
        return list(dict.fromkeys(wrong))


def _texts(fact: Fact) -> tuple[str, str, str]:
    return fact.label, fact.value or "", fact.why


def problems(
    answer: Analysis, facts: Sequence[Fact], about: Mapping[str, str], question: str
) -> list[str]:
    """What is wrong with an answer. Empty: it may be shown."""
    by_id = {f.id: f for f in facts}
    frame = list(about.values())
    anything = _Known([question, *frame, *(t for f in facts for t in _texts(f))])
    out: list[str] = []

    def numbers(where: str, text: str, known: _Known, table: str) -> None:
        wrong = known.unknown(text)
        if wrong:
            out.append(f"{where}: {', '.join(wrong)} is not in {table}")

    for name in ("observation", "uncertainty", "possible_interpretation"):
        numbers(name, getattr(answer, name), anything, "the table")
    for i, idea in enumerate(answer.research_ideas):
        numbers(f"research_ideas[{i}]", idea, anything, "the table")
    for name in ("supporting_evidence", "conflicting_evidence"):
        for i, item in enumerate(getattr(answer, name)):
            where = f"{name}[{i}]"
            cited = [by_id[id_] for id_ in item.facts if id_ in by_id]
            missing = [id_ for id_ in item.facts if id_ not in by_id]
            if missing:
                out.append(f"{where}: there is no figure {', '.join(missing)}")
            unproven = [f.id for f in cited if f.value is None]
            if unproven:
                out.append(f"{where}: {', '.join(unproven)} is not known, so it proves nothing")
            known = _Known([*frame, *(t for f in cited for t in _texts(f))])
            numbers(where, item.text, known, "the figures it names")
    for where, text in _all_texts(answer):
        claims = list(dict.fromkeys(m.group(0) for m in _CLAIMS.finditer(text)))
        if claims:
            out.append(f'{where}: may not say "{", ".join(claims)}"')
    return out


def _all_texts(answer: Analysis) -> Iterable[tuple[str, str]]:
    yield "observation", answer.observation
    for name in ("supporting_evidence", "conflicting_evidence"):
        for i, item in enumerate(getattr(answer, name)):
            yield f"{name}[{i}]", item.text
    yield "uncertainty", answer.uncertainty
    yield "possible_interpretation", answer.possible_interpretation
    for i, idea in enumerate(answer.research_ideas):
        yield f"research_ideas[{i}]", idea


def parse(text: str) -> tuple[Analysis | None, list[str]]:
    match = _TAG.search(text)
    if match is None:
        return None, ["the answer has no <analysis_json> block"]
    raw = _FENCE.sub("", match.group(1).strip()).strip()
    try:
        return Analysis.model_validate(json.loads(raw)), []
    except ShapeError as exc:
        return None, [
            f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}" for e in exc.errors()[:10]
        ]
    except ValueError as exc:
        return None, [f"the <analysis_json> block is not valid JSON: {exc}"]


def _repair(wrong: list[str]) -> str:
    listed = "\n".join(f"- {p}" for p in wrong[:20])
    return (
        f"The check refused that answer:\n<problems>\n{listed}\n</problems>\n"
        "Send the whole answer again in the same shape with these corrected. Leave a number out "
        "rather than change it into another one."
    )


def analyse(
    db: Session,
    user: User,
    *,
    facts: Sequence[Fact],
    about: Mapping[str, str],
    question: str = "",
    system: str = SYSTEM,
) -> dict[str, Any]:
    """`about`: what the table is about, in words the app chose. Outcome `shown`, `refused` (by the
    provider) or `rejected` (by the check; the text is not given)."""
    question = question.strip() or DEFAULT_QUESTION
    messages = [AIMessage("user", prompt(facts, about, question))]
    usage = Usage()
    wrong: list[str] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = service.run(
            db,
            user,
            use_case=USE_CASE,
            system=system,
            messages=tuple(messages),
            effort="medium",
            max_tokens=8000,
        )
        usage.add(response)
        if response.refused:
            return _result("refused", None, [], attempt, usage)
        answer, wrong = parse(response.text)
        if response.truncated and answer is None:
            wrong = ["the answer was cut off at the limit; write less"]
        if answer is not None:
            wrong = problems(answer, facts, about, question)
            if not wrong:
                return _result("shown", answer, [], attempt, usage)
        messages += [
            AIMessage("assistant", response.text or "(empty)"),
            AIMessage("user", _repair(wrong)),
        ]
    return _result("rejected", None, wrong, MAX_ATTEMPTS, usage)


def _result(
    outcome: str, answer: Analysis | None, wrong: list[str], attempts: int, usage: Usage
) -> dict[str, Any]:
    return {
        "outcome": outcome,
        "answer": None if answer is None else answer.model_dump(),
        "problems": wrong,
        "attempts": attempts,
        "usage": usage.to_dict(),
    }
