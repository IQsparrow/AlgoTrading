"""The contract every strategy importer fulfils (D106, docs/26).

An importer turns text from outside the platform into an unsaved strategy rule draft. The text is
data: it is parsed, never executed. Nothing here saves anything. An analyser (D109) is an importer
that is also given a context: stored candles and the AI framework.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, get_args

from sqlalchemy.orm import Session

from app.db.models import User
from app.strategies.validator import validate_dsl

SourceKind = Literal["json", "csv", "text"]
Market = Literal["india", "forex"]
Confidence = Literal["exact", "high", "medium", "low", "none"]
# exact: the source already was a rule document. high / medium: an analyser's own estimate.
# low: a shell whose entry and exit rules are not known. none: no draft.

KINDS: tuple[str, ...] = get_args(SourceKind)
MARKETS: tuple[str, ...] = get_args(Market)
MAX_SOURCE_BYTES = 262_144  # hard ceiling for any importer (UTF-8 bytes)
SOURCE_PATH = "source"  # error path for a problem with the source as a whole


MAX_OPTION_CHARS = 100  # an option value is a short id or a choice, never content


@dataclass(frozen=True)
class OptionSpec:
    """One named setting an importer needs beside the source (D109), e.g. the instrument to
    compare against. Values are short strings; `choices`, when given, lists the accepted ones."""

    name: str
    label: str
    required: bool = True
    help: str = ""
    choices: tuple[str, ...] = ()

    def to_public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "required": self.required,
            "help": self.help,
            "choices": list(self.choices),
        }


@dataclass(frozen=True)
class ImporterDescriptor:
    id: str
    name: str
    kinds: tuple[SourceKind, ...]
    help: str
    uses_ai: bool = False
    markets: tuple[Market, ...] = ("india", "forex")
    max_bytes: int = MAX_SOURCE_BYTES
    example: str = ""  # a short sample of an accepted source, shown to the user
    options: tuple[OptionSpec, ...] = ()

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kinds": list(self.kinds),
            "markets": list(self.markets),
            "help": self.help,
            "uses_ai": self.uses_ai,
            "max_bytes": self.max_bytes,
            "example": self.example,
            "options": [o.to_public() for o in self.options],
        }


@dataclass(frozen=True)
class ImportSource:
    """What the user submitted. `content` is hidden from repr so it never reaches a log line."""

    kind: str
    content: str = field(repr=False)
    filename: str = ""
    market: str = "india"
    options: dict[str, str] = field(default_factory=dict)  # see ImporterDescriptor.options


@dataclass(frozen=True)
class ImportIssue:
    path: str
    message: str


@dataclass
class ImportResult:
    """Always complete: a draft or none, why, what was understood and what was left out."""

    draft: dict[str, Any] | None = None
    valid: bool = False
    errors: list[ImportIssue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    confidence: Confidence = "none"
    summary: dict[str, Any] = field(default_factory=dict)

    def to_public(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "dsl_json": self.draft,
            "errors": [{"path": e.path, "message": e.message} for e in self.errors],
            "notes": list(self.notes),
            "unmapped": list(self.unmapped),
            "confidence": self.confidence,
            "summary": self.summary,
            "saved": False,  # the user saves a draft themself, through the strategies API
        }


def no_draft(message: str, *, notes: list[str] | None = None) -> ImportResult:
    """The result for a source nothing could be read from."""
    return ImportResult(
        errors=[ImportIssue(SOURCE_PATH, message)],
        notes=notes or ["Nothing could be read from this source, so there is no draft."],
    )


def checked(result: ImportResult) -> ImportResult:
    """Set `valid` and the validator's errors from the draft, with the validator a save uses.

    Importers call this last, so a draft is never reported valid on the importer's own word."""
    if result.draft is None:
        result.valid = False
        result.confidence = "none"
        return result
    outcome = validate_dsl(result.draft)
    result.valid = outcome.valid and not result.errors
    result.errors.extend(ImportIssue(e.path, e.message) for e in outcome.errors)
    return result


class StrategyImporter(Protocol):
    """One importer. Stateless, and given no database, user or network: it only reads `source`.

    `run` never raises on bad content; problems are returned in the result."""

    descriptor: ImporterDescriptor

    def run(self, source: ImportSource) -> ImportResult: ...


# --- Analysers (docs/26 section 7) -----------------------------------------------------------


@dataclass(frozen=True)
class AnalysisContext:
    """What an analyser may use beyond the source: stored market data and the AI framework,
    both on behalf of the signed-in user. It is for reading; an analyser saves no strategy."""

    db: Session = field(repr=False)
    user: User = field(repr=False)


class SourceAnalyser(Protocol):
    """An importer that also gets a context (`trade_history`, `bot_text`). Same source, result,
    limits and conformance kit as an importer. Register with `registry.register_analyser`."""

    descriptor: ImporterDescriptor

    def analyse(self, source: ImportSource, context: AnalysisContext) -> ImportResult: ...
