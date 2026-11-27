"""Registry of strategy importers (D106). Adding one = one module + one register() call."""

from __future__ import annotations

from app.core.errors import NotFoundError
from app.strategy_import.contract import ImporterDescriptor, SourceAnalyser, StrategyImporter

# Ids kept for the later bot-analysis work (docs/26 section 7). A plain importer cannot take them.
RESERVED_ANALYSER_IDS: tuple[str, ...] = ("trade_history", "bot_config")

_REGISTRY: dict[str, StrategyImporter] = {}
_ANALYSERS: dict[str, SourceAnalyser] = {}  # the extension slot; empty on purpose
_loaded = False


def register(importer: StrategyImporter) -> None:
    importer_id = importer.descriptor.id
    if importer_id in RESERVED_ANALYSER_IDS:
        raise ValueError(f"importer id {importer_id} is reserved for an analyser")
    if importer_id in _REGISTRY or importer_id in _ANALYSERS:
        raise ValueError(f"importer {importer_id} is already registered")
    _REGISTRY[importer_id] = importer


def register_analyser(analyser: SourceAnalyser) -> None:
    """EXTENSION POINT (docs/26 section 7). Nothing calls this yet."""
    analyser_id = analyser.descriptor.id
    if analyser_id in _REGISTRY or analyser_id in _ANALYSERS:
        raise ValueError(f"importer {analyser_id} is already registered")
    _ANALYSERS[analyser_id] = analyser


def get(importer_id: str) -> StrategyImporter | SourceAnalyser:
    _load_builtin()
    found = _REGISTRY.get(importer_id) or _ANALYSERS.get(importer_id)
    if found is None:
        raise NotFoundError(
            f"unknown importer: {importer_id}", details={"importer_id": importer_id}
        )
    return found


def is_analyser(importer_id: str) -> bool:
    return importer_id in _ANALYSERS


def descriptors() -> list[ImporterDescriptor]:
    _load_builtin()
    merged: dict[str, StrategyImporter | SourceAnalyser] = {**_REGISTRY, **_ANALYSERS}
    return [merged[key].descriptor for key in sorted(merged)]


def _load_builtin() -> None:
    """Import the built-in importers once. Each module registers itself."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    from app.strategy_import import rules_json, signal_list  # noqa: F401
