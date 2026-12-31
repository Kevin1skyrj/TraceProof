"""What the demo applications share: the tracing client and traced model calls.

Without configuration everything runs offline: traces are not sent, and rule-based stand-ins
take the place of a model. Set ``TRACEPROOF_API_KEY`` to send traces, and both
``DEMO_PROVIDER`` and ``DEMO_MODEL`` to call a real model, which may cost money.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from functools import cache

from traceproof import TraceProof
from traceproof_evaluators.setup import resources_from_environment
from traceproof_providers import ChatProvider, Completion, CompletionRequest

_CITATION = re.compile(r"\[([A-Za-z0-9/_-]+)\]")
REFUSAL = "do not know"

_client: TraceProof | None = None
# Called before each model call. The demo data uses it to simulate outages.
before_model_call: Callable[[], None] | None = None


def tracer() -> TraceProof:
    global _client
    if _client is None:
        key = os.environ.get("TRACEPROOF_API_KEY")
        _client = TraceProof(
            key or "not-configured",
            project="examples",
            base_url=os.environ.get("TRACEPROOF_ENDPOINT", "http://localhost:8000"),
            enabled=key is not None,
        )
    return _client


def use_tracer(client: TraceProof) -> None:
    """Replaces the client, for tests and for the demo data."""
    global _client
    _client = client


@cache
def _configured() -> tuple[ChatProvider, str] | None:
    name, model = os.environ.get("DEMO_PROVIDER"), os.environ.get("DEMO_MODEL")
    if not name or name == "offline":
        return None
    if not model:
        raise ValueError("Set DEMO_MODEL together with DEMO_PROVIDER")
    return resources_from_environment().chat(name), model


def call_model(
    span_name: str,
    request: CompletionRequest,
    offline: ChatProvider,
    prompt_version: str | None = None,
) -> Completion:
    """One traced model call. ``request.model`` names the offline stand-in."""
    provider = offline
    if configured := _configured():
        provider, model = configured
        request = request.model_copy(update={"model": model})
    shown = [m.model_dump(include={"role", "content"}) for m in request.messages]
    with tracer().span(span_name, kind="llm", input={"messages": shown}) as span:
        span.set_model(
            request.model,
            provider=provider.name,
            parameters={"max_output_tokens": request.max_output_tokens},
            prompt_version=prompt_version,
        )
        if before_model_call:
            before_model_call()
        completion = provider.complete(request)
        span.set_usage(
            input_tokens=completion.usage.input_tokens,
            output_tokens=completion.usage.output_tokens,
        )
        calls = [c.model_dump(include={"name", "arguments"}) for c in completion.tool_calls]
        span.set_output({"tool_calls": calls} if calls else completion.text)
        return completion


def citations(text: str) -> list[str]:
    return list(dict.fromkeys(_CITATION.findall(text)))


def is_refusal(text: str) -> bool:
    return REFUSAL in text.lower()
