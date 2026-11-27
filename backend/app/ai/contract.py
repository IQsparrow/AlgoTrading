"""The contract every AI provider fulfils (D94). Providers are plug-ins, like brokers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from app.brokers.contract import BrokerCredentials, FieldSpec
from app.core.errors import AppError

Credentials = BrokerCredentials  # the same encrypted secrets + plain config pair
Role = Literal["user", "assistant"]
Effort = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class AIMessage:
    role: Role
    content: str


@dataclass(frozen=True)
class AIRequest:
    system: str
    messages: tuple[AIMessage, ...]
    model: str
    max_tokens: int = 16000
    effort: Effort = "medium"


@dataclass(frozen=True)
class AIResponse:
    text: str
    model: str  # the model that actually answered
    input_tokens: int
    output_tokens: int
    refused: bool = False  # the provider declined for safety reasons
    truncated: bool = False  # the answer hit max_tokens


@dataclass(frozen=True)
class ModelInfo:
    id: str
    label: str
    tier: Literal["high", "mid", "fast"]


@dataclass(frozen=True)
class AIProviderDescriptor:
    id: str
    name: str
    fields: tuple[FieldSpec, ...]
    models: tuple[ModelInfo, ...]
    default_model: str
    docs_url: str = ""
    notes: str = ""

    def field_names(self, *, secret: bool) -> tuple[str, ...]:
        return tuple(f.name for f in self.fields if f.secret is secret)

    def to_public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "fields": [
                {
                    "name": f.name,
                    "label": f.label,
                    "secret": f.secret,
                    "required": f.required,
                    "help": f.help,
                    "choices": list(f.choices),
                }
                for f in self.fields
            ],
            "models": [{"id": m.id, "label": m.label, "tier": m.tier} for m in self.models],
            "default_model": self.default_model,
            "docs_url": self.docs_url,
            "notes": self.notes,
        }


class AIProvider(Protocol):
    descriptor: AIProviderDescriptor

    def validate(self, credentials: Credentials) -> list[str]:
        """Problems with the supplied values, found without any network call."""
        ...

    def complete(self, credentials: Credentials, request: AIRequest) -> AIResponse:
        """One request, one answer. Raises AIProviderError on failure. Never logs the key."""
        ...


class AINotConfigured(AppError):
    code = "AI_NOT_CONFIGURED"
    http_status = 409

    def __init__(self) -> None:
        super().__init__("No AI provider is set up. Add one under Settings → AI.")


class AIBudgetExceeded(AppError):
    code = "AI_BUDGET_EXCEEDED"
    http_status = 409


class AIProviderError(AppError):
    """The provider could not answer. `retryable` says whether trying again later may work."""

    code = "AI_PROVIDER_ERROR"
    http_status = 502

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message, {"retryable": retryable})
        self.retryable = retryable


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    models: list[str] = field(default_factory=list)

    def add(self, response: AIResponse) -> None:
        self.input_tokens += response.input_tokens
        self.output_tokens += response.output_tokens
        self.calls += 1
        if response.model not in self.models:
            self.models.append(response.model)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "calls": self.calls,
            "models": self.models,
        }
