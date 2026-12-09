"""Model providers. Each one exposes the same review() contract."""

from codereview.providers.anthropic_provider import AnthropicProvider
from codereview.providers.base import (
    ModelProvider,
    ProviderError,
    ProviderResponse,
    ReviewRequest,
)
from codereview.providers.mock import MockProvider
from codereview.providers.openai_provider import OpenAIProvider

__all__ = [
    "AnthropicProvider",
    "ModelProvider",
    "MockProvider",
    "OpenAIProvider",
    "ProviderError",
    "ProviderResponse",
    "ReviewRequest",
]
