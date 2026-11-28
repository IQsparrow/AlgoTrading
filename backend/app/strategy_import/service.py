"""Run one importer on one source (D106). The source checks live here, in one place, so every
importer and every later analyser gets the same limits. Nothing is stored and nothing is logged
about the content."""

from __future__ import annotations

from typing import Any, cast

from app.core.errors import ValidationError
from app.strategy_import import registry
from app.strategy_import.contract import (
    KINDS,
    MARKETS,
    MAX_OPTION_CHARS,
    MAX_SOURCE_BYTES,
    AnalysisContext,
    ImporterDescriptor,
    ImportResult,
    ImportSource,
    SourceAnalyser,
    StrategyImporter,
)

MAX_FILENAME_CHARS = 200
_TEXT_CONTROLS = "\t\n\r"
_REPLACEMENT = "�"  # what a decoder leaves behind when the bytes were not text
_BOM = "﻿"


def looks_binary(content: str) -> bool:
    return any(
        ch == _REPLACEMENT or (ch < " " and ch not in _TEXT_CONTROLS) or ch == "\x7f"
        for ch in content
    )


def _refuse(message: str, reason: str, **details: Any) -> ValidationError:
    return ValidationError(message, details={"reason": reason, **details})


def check_options(descriptor: ImporterDescriptor, options: dict[str, str]) -> dict[str, str]:
    """Only the options the importer declares, as short trimmed text. Blank means not given."""
    specs = {spec.name: spec for spec in descriptor.options}
    accepted = sorted(specs)
    unknown = sorted(set(options) - set(specs))
    if unknown:
        raise _refuse(
            f"{descriptor.name} does not take: {', '.join(unknown)[:200]}",
            "options",
            accepted=accepted,
        )
    clean = {name: str(value).strip() for name, value in options.items() if str(value).strip()}
    missing = [name for name, spec in specs.items() if spec.required and name not in clean]
    if missing:
        labels = ", ".join(specs[name].label for name in missing)
        raise _refuse(
            f"{descriptor.name} needs: {labels}", "options", accepted=accepted, missing=missing
        )
    for name, value in clean.items():
        choices = specs[name].choices
        if len(value) > MAX_OPTION_CHARS or (choices and value not in choices):
            wanted = f" must be one of: {', '.join(choices)}" if choices else " is too long"
            raise _refuse(
                f"{specs[name].label}{wanted}", "options", accepted=accepted, option=name
            )
    return clean


def check_source(descriptor: ImporterDescriptor, source: ImportSource) -> ImportSource:
    """Refuse a source no importer should see; return it cleaned of a leading byte-order mark."""
    limit = min(descriptor.max_bytes, MAX_SOURCE_BYTES)
    # Four bytes per character is the UTF-8 maximum, so a long text is refused without encoding it.
    if len(source.content) > limit or len(source.content.encode("utf-8", "replace")) > limit:
        raise _refuse(
            f"the source is too large (limit {limit} bytes)", "too_large", limit_bytes=limit
        )
    if source.kind not in KINDS or source.kind not in descriptor.kinds:
        raise _refuse(
            f"{descriptor.name} accepts: {', '.join(descriptor.kinds)}",
            "kind",
            accepted=list(descriptor.kinds),
        )
    if source.market not in MARKETS or source.market not in descriptor.markets:
        raise _refuse(
            f"market must be one of: {', '.join(descriptor.markets)}",
            "market",
            accepted=list(descriptor.markets),
        )
    if looks_binary(source.content):
        raise _refuse("the source is not text; binary files are not accepted", "binary")
    content = source.content.removeprefix(_BOM)
    if not content.strip():
        raise _refuse("the source is empty", "empty")
    return ImportSource(
        kind=source.kind,
        content=content,
        filename=source.filename[:MAX_FILENAME_CHARS],
        market=source.market,
        options=check_options(descriptor, source.options),
    )


def run_import(
    importer_id: str, source: ImportSource, context: AnalysisContext | None = None
) -> dict[str, Any]:
    importer = registry.get(importer_id)
    cleaned = check_source(importer.descriptor, source)
    if registry.is_analyser(importer_id):
        if context is None:
            raise ValidationError(f"{importer.descriptor.name} needs a signed-in user")
        result: ImportResult = cast(SourceAnalyser, importer).analyse(cleaned, context)
    else:
        result = cast(StrategyImporter, importer).run(cleaned)
    return {"importer_id": importer_id, "filename": cleaned.filename, **result.to_public()}
