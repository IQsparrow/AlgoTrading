"""Registry of Telegram readers (D107). Adding a reader = one module + one register() call."""

from __future__ import annotations

from app.core.errors import NotFoundError
from app.telegram.contract import ReaderDescriptor, TelegramReader

_REGISTRY: dict[str, TelegramReader] = {}


def register(reader: TelegramReader) -> None:
    reader_id = reader.descriptor.id
    if reader_id in _REGISTRY:
        raise ValueError(f"Telegram reader {reader_id} is already registered")
    _REGISTRY[reader_id] = reader


def get(reader_id: str) -> TelegramReader:
    _load_builtin()
    try:
        return _REGISTRY[reader_id]
    except KeyError:
        raise NotFoundError(f"unknown Telegram reader: {reader_id}") from None


def descriptors() -> list[ReaderDescriptor]:
    _load_builtin()
    return [_REGISTRY[key].descriptor for key in sorted(_REGISTRY)]


def _load_builtin() -> None:
    if "bot_api" in _REGISTRY:
        return
    from app.telegram import bot_api  # noqa: F401
