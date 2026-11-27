"""Anthropic (Claude) as an AI provider (D94), through the official `anthropic` SDK.

One request per call, no tools. Thinking is adaptive (the model default); depth is set with
`output_config.effort`. A safety decline is returned as `refused=True`, never raised as an error.
"""

from __future__ import annotations

import anthropic
from anthropic.types.beta import BetaMessageParam

from app.ai import registry
from app.ai.contract import (
    AIProviderDescriptor,
    AIProviderError,
    AIRequest,
    AIResponse,
    Credentials,
    ModelInfo,
)
from app.brokers.contract import FieldSpec, missing_required

PROVIDER_ID = "anthropic"
TIMEOUT_SECONDS = 180.0
# Server-side refusal fallback: on a policy decline the API re-runs the request on a fallback
# model inside the same call. Not offered for the Haiku tier.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
NO_FALLBACK_MODELS = frozenset({"claude-haiku-5-5"})

DESCRIPTOR = AIProviderDescriptor(
    id=PROVIDER_ID,
    name="Anthropic (Claude)",
    fields=(
        FieldSpec("api_key", "API key", secret=True, help="Create one in the Anthropic Console."),
    ),
    models=(
        ModelInfo("claude-opus-5-5", "Claude Opus 5.5", "high"),
        ModelInfo("claude-sonnet-5-5", "Claude Sonnet 5.5", "mid"),
        ModelInfo("claude-haiku-5-5", "Claude Haiku 5.5", "fast"),
    ),
    default_model="claude-opus-5-5",
    docs_url="https://platform.claude.com/docs",
    notes="Usage is billed by Anthropic to the key's account.",
)


def _client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=2)


class AnthropicProvider:
    descriptor = DESCRIPTOR

    def validate(self, credentials: Credentials) -> list[str]:
        return missing_required(DESCRIPTOR, credentials)

    def complete(self, credentials: Credentials, request: AIRequest) -> AIResponse:
        client = _client(credentials.get("api_key").strip())
        messages: list[BetaMessageParam] = []
        for message in request.messages:
            if message.role == "assistant":
                messages.append({"role": "assistant", "content": message.content})
            else:
                messages.append({"role": "user", "content": message.content})
        try:
            if request.model in NO_FALLBACK_MODELS:
                response = client.beta.messages.create(
                    model=request.model,
                    max_tokens=request.max_tokens,
                    system=request.system,
                    output_config={"effort": request.effort},
                    messages=messages,
                )
            else:
                response = client.beta.messages.create(
                    model=request.model,
                    max_tokens=request.max_tokens,
                    system=request.system,
                    output_config={"effort": request.effort},
                    betas=[FALLBACK_BETA],
                    fallbacks="default",
                    messages=messages,
                )
        except anthropic.AuthenticationError:
            raise AIProviderError("The AI provider rejected the API key.") from None
        except anthropic.PermissionDeniedError:
            raise AIProviderError("The API key is not allowed to use this model.") from None
        except anthropic.NotFoundError:
            raise AIProviderError(f"The model {request.model} was not found.") from None
        except anthropic.BadRequestError as exc:
            raise AIProviderError(f"The AI provider refused the request: {exc.message}") from None
        except anthropic.RateLimitError:
            raise AIProviderError(
                "The AI provider is rate limiting this key. Try again shortly.", retryable=True
            ) from None
        except anthropic.APIStatusError as exc:
            raise AIProviderError(
                f"The AI provider returned an error (HTTP {exc.status_code}).",
                retryable=exc.status_code >= 500,
            ) from None
        except anthropic.APIConnectionError:
            raise AIProviderError("Could not reach the AI provider.", retryable=True) from None

        text = "".join(block.text for block in response.content if block.type == "text")
        return AIResponse(
            text=text,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            refused=response.stop_reason == "refusal",
            truncated=response.stop_reason == "max_tokens",
        )


registry.register(AnthropicProvider())
