"""Importer `rules_json`: this platform's own strategy rule document, as JSON (D106).

It makes export and import between installations possible. The text is parsed as JSON and checked
by the same validator a save uses; it is never evaluated.
"""

from __future__ import annotations

import json
from typing import Any

from app.strategy_import import registry
from app.strategy_import.contract import (
    SOURCE_PATH,
    ImporterDescriptor,
    ImportIssue,
    ImportResult,
    ImportSource,
    checked,
    no_draft,
)

WRAPPER_KEY = "dsl_json"
VERSION_KEY = "dsl_schema_version"


class _Reader:
    """Reads JSON with numbers kept exact and repeated keys noticed."""

    def __init__(self) -> None:
        self.decimals = 0
        self.repeated: list[str] = []

    def _float(self, text: str) -> str:
        self.decimals += 1
        return text  # kept as text: money is Decimal, never float

    @staticmethod
    def _constant(name: str) -> Any:
        raise ValueError(f"{name} is not a number the platform accepts")

    def _pairs(self, pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out and key not in self.repeated:
                self.repeated.append(key)
            out[key] = value
        return out

    def read(self, text: str) -> Any:
        return json.loads(
            text,
            parse_float=self._float,
            parse_constant=self._constant,
            object_pairs_hook=self._pairs,
        )


def _describe(document: dict[str, Any], market: str) -> list[str]:
    """Plain-language lines about a document, read defensively: it may not be valid."""
    notes: list[str] = []
    meta = document.get("meta")
    name = meta.get("name") if isinstance(meta, dict) else None
    version = document.get(VERSION_KEY)
    notes.append(
        f"Read a rule document, schema version {version if isinstance(version, str) else '?'}"
        + (f', named "{name}".' if isinstance(name, str) and name else ".")
    )
    context = document.get("context")
    context = context if isinstance(context, dict) else {}
    indicators = document.get("indicators")
    parts = []
    if isinstance(context.get("timeframe"), str):
        parts.append(f"timeframe {context['timeframe']}")
    if isinstance(indicators, list):
        parts.append(f"{len(indicators)} indicator(s)")
    parts.append("long and short rules" if "short_entry" in document else "long rules only")
    if document.get("option") is not None:
        parts.append("an option selector")
    if context.get("exit_time") is not None:
        parts.append(f"a time exit at {context['exit_time']} IST")
    notes.append("It has " + ", ".join(parts) + ".")
    sessions = context.get("market_sessions")
    if sessions is not None:
        notes.append(
            "It uses Forex market sessions, so it runs on Forex pairs only"
            + (" and will be refused on an Indian instrument." if market == "india" else ".")
        )
    elif market == "forex":
        if context.get("session_filter") is not None or context.get("exit_time") is not None:
            notes.append(
                "Its entry session and time exit are IST clock times; on a Forex pair they stay "
                "IST. Use market sessions (schema version 1.4) for Forex hours."
            )
        if document.get("option") is not None:
            notes.append("The option selector is for Indian index options, not for a Forex pair.")
    return notes


class RulesJsonImporter:
    descriptor = ImporterDescriptor(
        id="rules_json",
        name="Rule document (JSON)",
        kinds=("json",),
        help=(
            "A strategy rule document in this platform's own format, any schema version from "
            "1.0 to 1.4, Indian or Forex. Paste the document itself or an exported version that "
            "holds it under dsl_json. Use it to move a strategy between installations."
        ),
        example='{"dsl_schema_version": "1.0", "meta": {"name": "..."}, "context": {...}, ...}',
    )

    def run(self, source: ImportSource) -> ImportResult:
        reader = _Reader()
        try:
            parsed = reader.read(source.content)
        except RecursionError:
            return no_draft("the JSON is nested too deeply to be a rule document")
        except ValueError as exc:
            return no_draft(f"the text is not valid JSON: {exc}")
        if not isinstance(parsed, dict):
            return no_draft("a rule document is a JSON object; this is not one")

        result = ImportResult(confidence="exact")
        document = parsed
        if VERSION_KEY not in parsed and WRAPPER_KEY in parsed:
            inner = parsed[WRAPPER_KEY]
            if not isinstance(inner, dict):
                return no_draft(f"{WRAPPER_KEY} is not a JSON object")
            document = inner
            result.notes.append(f"Took the rule document from the {WRAPPER_KEY} field.")
            extras = sorted(key for key in parsed if key != WRAPPER_KEY)
            if extras:
                result.unmapped.append(
                    "Not carried over from the exported version (a saved copy gets its own): "
                    + ", ".join(extras)
                )
        result.draft = document
        result.notes.extend(_describe(document, source.market))
        if reader.decimals:
            result.notes.append(
                f"{reader.decimals} bare decimal number(s) were read as exact text, not as "
                "floating-point numbers."
            )
        result.errors.extend(
            ImportIssue(SOURCE_PATH, f'the key "{key}" appears more than once in one object')
            for key in reader.repeated
        )
        checked(result)
        result.notes.append(
            "The document passed validation. Nothing is saved until you save it."
            if result.valid
            else "The document did not pass validation; the problems are listed with their "
            "paths. It is loaded as it is so you can correct it."
        )
        return result


registry.register(RulesJsonImporter())
