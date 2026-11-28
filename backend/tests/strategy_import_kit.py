"""Conformance kit for strategy importers (D106) and analysers (D109), and a minimal example
analyser.

`assert_conforms(importer, samples)` is the bar every importer and every analyser must clear
(docs/26_STRATEGY_IMPORT.md). `ExampleAnalyser` is the smallest thing that fits the analyser
slot; it shows the plug point works and analyses nothing.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.db.base import Base
from app.strategies.templates import list_templates
from app.strategies.validator import validate_dsl
from app.strategy_import import service
from app.strategy_import.contract import (
    KINDS,
    MARKETS,
    MAX_SOURCE_BYTES,
    AnalysisContext,
    ImporterDescriptor,
    ImportResult,
    ImportSource,
    checked,
)

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
CONFIDENCE = ("exact", "high", "medium", "low", "none")
RUNS_CODE = {"eval", "exec", "compile", "__import__"}
LOADS_CODE = {"importlib", "subprocess", "pickle", "marshal", "runpy", "shelve", "code", "ctypes"}
# The source is never written to disk, by an importer or an analyser.
WRITES_FILES = {"os", "pathlib", "tempfile", "shutil"}
# A plain importer gets only the source: no database and no network.
NOT_FOR_IMPORTERS = {"sqlalchemy", "app.db", "httpx", "requests", "socket", "urllib", "app.ai"}
# An analyser that does not declare `uses_ai` may read the database but not reach AI or a network.
NOT_WITHOUT_AI = {"httpx", "requests", "socket", "urllib", "app.ai"}
# An analyser's draft is a reading or a fit, so it never claims more than "medium", and its notes
# must say it is a hypothesis to backtest (docs/26 section 7).
ANALYSER_CONFIDENCE = ("medium", "low", "none")
# The only table an importer may add rows to: the AI call log, and only when it declares AI.
AI_LOG_TABLE = "ai_calls"

# Text no importer may choke on. None of it is ever run.
HOSTILE = (
    "x",
    "{",
    "[1, 2",
    "null",
    "[]",
    '"just a string"',
    "{}",
    '{"dsl_json": 5}',
    '{"dsl_schema_version": "9.9"}',
    '{"a": NaN, "b": Infinity}',
    "[" * 50_000,
    '{"a":' * 5_000,
    "__import__('os').system('echo run')",
    "import os\nos.remove('x')",
    "=cmd|' /C calc'!A0,ENTER_LONG",
    "timestamp,action\n",
    "timestamp,action\nnot-a-time,ENTER_LONG\n",
    "timestamp,action\n2026-11-27T09:30:00+05:30,BUY\n",
    "timestamp,action\n9999-12-31T23:59:59-14:00,ENTER_LONG\n",
    'timestamp,action\n"2026-11-27T09:30:00,ENTER_LONG\n',
    "a,b,c\n1,2,3\n",
    ",\n,\n",
    "ａｂｃ　日本語 🙂 ‮",
    "x," * 20_000,
    "y" * 150_000,
)


def table_counts(db: Session) -> dict[str, int]:
    return {
        table.name: db.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


def call(importer: Any, source: ImportSource, context: AnalysisContext | None) -> ImportResult:
    if hasattr(importer, "analyse"):
        assert context is not None, "an analyser is tested with a context"
        return importer.analyse(source, context)
    return importer.run(source)


def assert_analyser_is_honest(result: ImportResult) -> None:
    """What an analyser returns is a hypothesis, and it says so."""
    assert result.confidence in ANALYSER_CONFIDENCE, "an analyser never claims exact or high"
    if result.draft is not None:
        told = " ".join(result.notes).lower()
        assert "hypothesis" in told and "backtest" in told, "say it is a hypothesis to backtest"


def assert_result_shape(result: ImportResult) -> None:
    assert isinstance(result, ImportResult)
    assert result.notes, "notes are never empty"
    assert all(isinstance(n, str) and n.strip() for n in result.notes)
    assert all(isinstance(u, str) and u.strip() for u in result.unmapped)
    assert result.confidence in CONFIDENCE
    if result.draft is None:
        assert result.errors, "no draft needs a reason"
        assert result.valid is False
        assert result.confidence == "none"
    else:
        assert result.confidence != "none"
        # Valid means the platform's own validator agrees; otherwise the errors say why not.
        assert result.valid is (validate_dsl(result.draft).valid and not result.errors)
        assert result.valid or result.errors
    public = result.to_public()
    assert public["saved"] is False
    assert json.loads(json.dumps(public)) == public, "the result is plain JSON, no floats lost"


def _assert_source_is_data(importer: Any) -> None:
    module = inspect.getmodule(type(importer))
    assert module is not None
    tree = ast.parse(inspect.getsource(module))
    banned = LOADS_CODE | WRITES_FILES
    if not hasattr(importer, "analyse"):
        banned |= NOT_FOR_IMPORTERS
    elif not importer.descriptor.uses_ai:
        banned |= NOT_WITHOUT_AI
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in RUNS_CODE, f"{node.func.id}() is not allowed in an importer"
            assert node.func.id != "open", "an importer does not open files"
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            hit = [b for b in banned if name == b or name.startswith(b + ".")]
            assert not hit, f"an importer must not import {name}"


def assert_conforms(
    importer: Any,
    samples: list[ImportSource],
    *,
    db: Session | None = None,
    context: AnalysisContext | None = None,
    expect_draft: bool = True,
) -> None:
    """`samples` are sources this importer turns into a draft. `db`, when given, proves that
    nothing was written anywhere. `expect_draft=False` is for running an AI analyser with no AI
    provider set up: every rule still holds, but no sample can yield a draft."""
    d: ImporterDescriptor = importer.descriptor
    assert ID_PATTERN.match(d.id), "id must be a short lowercase slug"
    assert d.name.strip() and d.help.strip(), "name and help text are required"
    assert d.kinds and set(d.kinds) <= set(KINDS)
    assert d.markets and set(d.markets) <= set(MARKETS)
    assert 0 < d.max_bytes <= MAX_SOURCE_BYTES
    assert isinstance(d.uses_ai, bool)
    is_analyser = hasattr(importer, "analyse")
    assert not d.uses_ai or is_analyser, "only an analyser may use AI"
    names = [o.name for o in d.options]
    assert len(set(names)) == len(names) and all(ID_PATTERN.match(n) for n in names)
    assert all(o.label.strip() for o in d.options), "an option needs a label"
    assert json.loads(json.dumps(d.to_public()))["id"] == d.id
    _assert_source_is_data(importer)

    before = table_counts(db) if db is not None else None
    templates = list_templates()

    assert samples, "give at least one source that yields a draft"
    for sample in samples:
        cleaned = service.check_source(d, sample)
        result = call(importer, cleaned, context)
        assert_result_shape(result)
        assert (result.draft is not None) is expect_draft, "a sample must yield a draft"
        if is_analyser:
            assert_analyser_is_honest(result)
        again = call(importer, cleaned, context)
        if not d.uses_ai:
            assert again.to_public() == result.to_public(), "same source, same result"

    # Bad content never raises and never yields a draft that claims more than the validator.
    # The sample's options go along, so the text reaches the importer's own reading of it.
    options = dict(samples[0].options)
    for kind in d.kinds:
        for market in d.markets:
            for text in HOSTILE:
                source = ImportSource(
                    kind=kind, content=text[: d.max_bytes], market=market, options=options
                )
                result = call(importer, source, context)
                assert_result_shape(result)
                if is_analyser:
                    assert_analyser_is_honest(result)
    # Without its options an importer still answers; it never raises.
    assert_result_shape(call(importer, ImportSource(kind=d.kinds[0], content="x"), context))

    # The shared checks refuse what no importer should see.
    kind = d.kinds[0]
    refusals = {
        "too_large": ImportSource(kind=kind, content="a" * (d.max_bytes + 1)),
        "binary": ImportSource(kind=kind, content="PK\x03\x04\x00\x00binary"),
        "empty": ImportSource(kind=kind, content="  \n "),
        "market": ImportSource(kind=kind, content="x", market="mars"),
        "kind": ImportSource(kind="exe", content="x"),
    }
    for reason, source in refusals.items():
        with pytest.raises(ValidationError) as caught:
            service.check_source(d, source)
        assert caught.value.details is not None and caught.value.details["reason"] == reason
    multibyte = ImportSource(kind=kind, content="₹" * (d.max_bytes // 3 + 1))  # 3 bytes each
    with pytest.raises(ValidationError):
        service.check_source(d, multibyte)
    # Options: only the declared ones, and every required one.
    wrong_options = [{**options, "not_an_option": "1"}]
    for required in [o.name for o in d.options if o.required]:
        wrong_options.append({k: v for k, v in options.items() if k != required})
    for bad in wrong_options:
        with pytest.raises(ValidationError) as caught:
            service.check_source(d, ImportSource(kind=kind, content="x", options=bad))
        assert caught.value.details is not None and caught.value.details["reason"] == "options"

    assert list_templates() == templates, "an importer must not change the built-in templates"
    if db is not None and before is not None:
        after = table_counts(db)
        if d.uses_ai:  # the AI framework logs each call (no prompt, no answer)
            assert after.pop(AI_LOG_TABLE) >= before.pop(AI_LOG_TABLE)
        assert after == before, "an importer never saves anything"


class ExampleAnalyser:
    """Fits the analyser slot (docs/26 section 7). It analyses nothing: it hands back the
    outside-signals template and says so. A real analyser replaces the body of `analyse`."""

    descriptor = ImporterDescriptor(
        id="example_analyser",
        name="Example analyser (tests only)",
        kinds=("csv",),
        help="Shows that an analyser plugs in. It does not analyse anything.",
    )

    def __init__(self) -> None:
        self.seen_user_ids: list[str] = []

    def analyse(self, source: ImportSource, context: AnalysisContext) -> ImportResult:
        self.seen_user_ids.append(context.user.id)
        draft = next(t["dsl_json"] for t in list_templates() if t["id"] == "manual_signals")
        return checked(
            ImportResult(
                draft=draft,
                confidence="low",
                notes=[
                    "Example analyser: no analysis was done. Anything an analyser returns is a "
                    "hypothesis to backtest."
                ],
                unmapped=[f"All {len(source.content.splitlines())} line(s) of the source."],
            )
        )
