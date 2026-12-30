"""Provider-independent LLM and embedding adapters."""

from traceproof_providers.anthropic import AnthropicProvider
from traceproof_providers.errors import (
    AuthenticationFailed,
    InvalidRequest,
    InvalidResponse,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    UnsupportedFeature,
)
from traceproof_providers.gemini import GeminiProvider
from traceproof_providers.offline import HashingEmbedder, ScriptedProvider
from traceproof_providers.ollama import OllamaProvider
from traceproof_providers.openai_compatible import OpenAICompatibleProvider
from traceproof_providers.types import (
    ChatProvider,
    Completion,
    CompletionRequest,
    EmbeddingProvider,
    Embeddings,
    Message,
    ToolRequest,
    ToolSpec,
    Usage,
)

__all__ = [
    "AnthropicProvider",
    "AuthenticationFailed",
    "ChatProvider",
    "Completion",
    "CompletionRequest",
    "EmbeddingProvider",
    "Embeddings",
    "GeminiProvider",
    "HashingEmbedder",
    "InvalidRequest",
    "InvalidResponse",
    "Message",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "ProviderError",
    "ProviderTimeout",
    "ProviderUnavailable",
    "RateLimited",
    "ScriptedProvider",
    "ToolRequest",
    "ToolSpec",
    "UnsupportedFeature",
    "Usage",
]
