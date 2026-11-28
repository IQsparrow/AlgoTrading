"""Registry of Telegram readers (D107). Adding a reader = one module + one register() call."""

from __future__ import annotations

from app.core.config import get_settings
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


def is_enabled(descriptor: ReaderDescriptor) -> bool:
    """False while the owner's switch for this reader is off (D110): not offered, not read."""
    if not descriptor.enabled_by:
        return True
    return getattr(get_settings(), descriptor.enabled_by, False) is True


def descriptors() -> list[ReaderDescriptor]:
    """The readers a user may choose for a new connection."""
    _load_builtin()
    found = [_REGISTRY[key].descriptor for key in sorted(_REGISTRY)]
    return [d for d in found if is_enabled(d)]


def _load_builtin() -> None:
    if "bot_api" in _REGISTRY:
        return
    from app.telegram import (
        bot_api,  # noqa: F401
        user_account,  # noqa: F401  (does not import the client library)
    )
