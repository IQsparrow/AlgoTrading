"""Registry of broker integrations (D90). Adding a broker = one module + one register() call."""

from __future__ import annotations

from app.brokers.contract import BrokerDescriptor, BrokerIntegration
from app.core.errors import NotFoundError

_REGISTRY: dict[str, BrokerIntegration] = {}


def register(integration: BrokerIntegration) -> None:
    broker_id = integration.descriptor.id
    if broker_id in _REGISTRY:
        raise ValueError(f"broker {broker_id} is already registered")
    _REGISTRY[broker_id] = integration


def get(broker_id: str) -> BrokerIntegration:
    _load_builtin()
    try:
        return _REGISTRY[broker_id]
    except KeyError:
        raise NotFoundError(f"unknown broker: {broker_id}") from None


def descriptors() -> list[BrokerDescriptor]:
    _load_builtin()
    return [_REGISTRY[key].descriptor for key in sorted(_REGISTRY)]


def _load_builtin() -> None:
    """Import the built-in integrations; each module registers itself, once. Always all of them:
    one may have been imported alone before (the Indian order flow imports Upstox)."""
    from app.brokers import flattrade, upstox  # noqa: F401
