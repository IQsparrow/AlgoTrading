"""Conformance kit for strategy importers (D106) and a minimal example analyser.

`assert_conforms(importer, samples)` is the bar every importer and every later analyser must
clear (docs/26_STRATEGY_IMPORT.md). `ExampleAnalyser` is the smallest thing that fits the
analyser slot; it shows the plug point works and analyses nothing.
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
# A plain importer gets only the source: no database and no network.
NOT_FOR_IMPORTERS = {"sqlalchemy", "app.db", "httpx", "requests", "socket", "urllib", "app.ai"}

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
    banned = LOADS_CODE if hasattr(importer, "analyse") else LOADS_CODE | NOT_FOR_IMPORTERS
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in RUNS_CODE, f"{node.func.id}() is not allowed in an importer"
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
) -> None:
    """`samples` are sources this importer turns into a draft. `db`, when given, proves that
    nothing was written anywhere."""
    d: ImporterDescriptor = importer.descriptor
    assert ID_PATTERN.match(d.id), "id must be a short lowercase slug"
    assert d.name.strip() and d.help.strip(), "name and help text are required"
    assert d.kinds and set(d.kinds) <= set(KINDS)
    assert d.markets and set(d.markets) <= set(MARKETS)
    assert 0 < d.max_bytes <= MAX_SOURCE_BYTES
    assert isinstance(d.uses_ai, bool)
    assert json.loads(json.dumps(d.to_public()))["id"] == d.id
    _assert_source_is_data(importer)

    before = table_counts(db) if db is not None else None
    templates = list_templates()

    assert samples, "give at least one source that yields a draft"
    for sample in samples:
        cleaned = service.check_source(d, sample)
        result = call(importer, cleaned, context)
        assert_result_shape(result)
        assert result.draft is not None, "a sample must yield a draft"
        again = call(importer, cleaned, context)
        if not d.uses_ai:
            assert again.to_public() == result.to_public(), "same source, same result"

    # Bad content never raises and never yields a draft that claims more than the validator.
    for kind in d.kinds:
        for market in d.markets:
            for text in HOSTILE:
                source = ImportSource(kind=kind, content=text[: d.max_bytes], market=market)
                assert_result_shape(call(importer, source, context))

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

    assert list_templates() == templates, "an importer must not change the built-in templates"
    if db is not None:
        assert table_counts(db) == before, "an importer never saves anything"


class ExampleAnalyser:
    """Fits the analyser slot (docs/26 section 7). It analyses nothing: it hands back the
    outside-signals template and says so. A real analyser replaces the body of `analyse`."""

    descriptor = ImporterDescriptor(
        id="trade_history",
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
                notes=["Example analyser: no analysis was done."],
                unmapped=[f"All {len(source.content.splitlines())} line(s) of the source."],
            )
        )
