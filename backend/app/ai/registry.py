"""Registry of AI providers (D94). Adding a provider = one module + one register() call."""

from __future__ import annotations

from app.ai.contract import AIProvider, AIProviderDescriptor
from app.core.errors import NotFoundError

_REGISTRY: dict[str, AIProvider] = {}


def register(provider: AIProvider) -> None:
    provider_id = provider.descriptor.id
    if provider_id in _REGISTRY:
        raise ValueError(f"AI provider {provider_id} is already registered")
    _REGISTRY[provider_id] = provider


def get(provider_id: str) -> AIProvider:
    _load_builtin()
    try:
        return _REGISTRY[provider_id]
    except KeyError:
        raise NotFoundError(f"unknown AI provider: {provider_id}") from None


def descriptors() -> list[AIProviderDescriptor]:
    _load_builtin()
    return [_REGISTRY[key].descriptor for key in sorted(_REGISTRY)]


def _load_builtin() -> None:
    if _REGISTRY:
        return
    from app.ai import anthropic_provider  # noqa: F401
