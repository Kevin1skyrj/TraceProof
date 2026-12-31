"""Builds evaluators and their providers from configuration and the environment."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from functools import cache
from typing import cast

from traceproof_core.gates import EvaluationConfig, Price
from traceproof_core.pricing import estimate_cost
from traceproof_evaluators.base import Evaluator, Resources
from traceproof_evaluators.offline_judge import offline_judge
from traceproof_evaluators.registry import create
from traceproof_providers import (
    AnthropicProvider,
    ChatProvider,
    EmbeddingProvider,
    GeminiProvider,
    HashingEmbedder,
    OllamaProvider,
    OpenAICompatibleProvider,
    Usage,
)
from traceproof_providers.offline import extractive_model


class MissingCredential(ValueError):
    pass


def _build(name: str, env: Mapping[str, str]) -> object:
    def key(variable: str) -> str:
        if not (value := env.get(variable)):
            raise MissingCredential(f"The {name} provider needs {variable}")
        return value

    if name == "anthropic":
        return AnthropicProvider(key("ANTHROPIC_API_KEY"))
    if name == "gemini":
        return GeminiProvider(key("GEMINI_API_KEY"))
    if name == "openai":
        if base_url := env.get("OPENAI_BASE_URL"):
            # Local servers often need no key and know only the older field name.
            return OpenAICompatibleProvider(
                env.get("OPENAI_API_KEY"), base_url, limit_field="max_tokens"
            )
        return OpenAICompatibleProvider(key("OPENAI_API_KEY"))
    if name == "ollama":
        return OllamaProvider(env.get("OLLAMA_BASE_URL") or "http://localhost:11434")
    raise ValueError(f"Unknown provider {name!r}")


def resources_from_environment(
    prices: Mapping[str, Price] | None = None, env: Mapping[str, str] = os.environ
) -> Resources:
    """Endpoints and keys come only from the operator's environment, never from a dataset."""
    build = cache(lambda name: _build(name, env))

    def chat(name: str) -> ChatProvider:
        return offline_judge() if name == "offline" else cast(ChatProvider, build(name))

    def embedding(name: str) -> EmbeddingProvider:
        if name == "offline":
            return HashingEmbedder()
        provider = build(name)
        if not hasattr(provider, "embed"):
            raise ValueError(f"The {name} provider has no embeddings")
        return cast(EmbeddingProvider, provider)

    def generator(name: str) -> ChatProvider:
        return extractive_model() if name == "offline" else cast(ChatProvider, build(name))

    return Resources(
        chat=chat, embedding=embedding, price=_pricer(prices or {}), generator=generator
    )


def _pricer(prices: Mapping[str, Price]) -> Callable[[str, str, Usage], float | None]:
    def price(provider: str, model: str, usage: Usage) -> float | None:
        if provider == "offline":
            return 0.0  # runs in this process and is never billed
        known = prices.get(f"{provider}/{model}")
        if known is None:
            return None
        cost = estimate_cost(usage.input_tokens, usage.output_tokens, known.input, known.output)
        return None if cost is None else float(cost)

    return price


def build_evaluators(
    config: EvaluationConfig, env: Mapping[str, str] = os.environ
) -> list[Evaluator]:
    """Fails before the run starts if an evaluator is unknown, invalid or lacks a key."""
    resources = resources_from_environment(config.prices, env)
    evaluators = [create(e.name, e.config, resources) for e in config.evaluators]
    for evaluator in evaluators:
        provider = getattr(evaluator, "provider", None)
        if provider is not None:
            (resources.chat if evaluator.category == "judge" else resources.embedding)(provider)
    return evaluators
