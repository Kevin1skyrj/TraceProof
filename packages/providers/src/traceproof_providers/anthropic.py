"""Anthropic Messages API, version 2026-10-21."""

from __future__ import annotations

from typing import Any

from traceproof_providers.errors import InvalidResponse, UnsupportedFeature
from traceproof_providers.http import HttpProvider, token_count, total
from traceproof_providers.types import (
    Completion,
    CompletionRequest,
    Finish,
    Message,
    ToolRequest,
    Usage,
)

API_VERSION = "2026-10-21"
_FINISH: dict[str, Finish] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "tool_use": "tool_calls",
    "refusal": "refusal",
    "schema_enforcement_failed": "schema_failed",
}


class AnthropicProvider(HttpProvider):
    name = "anthropic"

    def __init__(
        self, api_key: str, base_url: str = "https://api.anthropic.com", **options: Any
    ) -> None:
        headers = {"x-api-key": api_key, "anthropic-version": API_VERSION}
        super().__init__(base_url, headers=headers, **options)

    def complete(self, request: CompletionRequest) -> Completion:
        if request.temperature is not None:
            # Refused here, because dropping it would record a setting that never applied.
            raise UnsupportedFeature("anthropic: this API version does not accept temperature")
        body: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_output_tokens,
            "messages": _messages(request.messages),
        }
        if request.system:
            body["system"] = request.system
        if request.json_schema:
            body["output_config"] = {
                "format": {"type": "json_schema", "schema": request.json_schema}
            }
        if request.tools:
            body["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters}
                for t in request.tools
            ]
        data, latency = self._post("/v1/messages", body)
        try:
            blocks = data["content"]
            finish = _FINISH.get(data["stop_reason"], "other")
            texts = [b["text"] for b in blocks if b["type"] == "text"]
            # A tool call is complete only when the turn stopped in order to call it.
            calls = [
                ToolRequest(id=b["id"], name=b["name"], arguments=b["input"])
                for b in blocks
                if b["type"] == "tool_use" and finish == "tool_calls"
            ]
            usage = data.get("usage") or {}
            return Completion(
                # With structured output the JSON is in the last text block.
                text=(texts[-1] if texts else "") if request.json_schema else "".join(texts),
                finish=finish,
                model=data["model"],
                usage=Usage(
                    # input_tokens alone leaves out what was read from or written to a cache.
                    input_tokens=total(
                        token_count(usage.get("input_tokens")),
                        token_count(usage.get("cache_creation_input_tokens")),
                        token_count(usage.get("cache_read_input_tokens")),
                    ),
                    output_tokens=token_count(usage.get("output_tokens")),
                ),
                tool_calls=calls,
                latency_ms=latency,
                provider_content={"anthropic": blocks},
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"anthropic: unexpected response: {exc!r}"[:500]) from exc


def _messages(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    results: list[dict[str, Any]] | None = None
    for message in messages:
        if message.role == "tool":
            # All results of one turn must arrive together in a single user message.
            if results is None:
                results = []
                out.append({"role": "user", "content": results})
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": message.content,
                    "is_error": message.is_error,
                }
            )
            continue
        results = None
        content: Any = message.content
        native = message.provider_content
        if isinstance(native, dict) and "anthropic" in native:
            content = native["anthropic"]  # keeps thinking blocks exactly as they were sent
        elif message.tool_calls:
            text = [{"type": "text", "text": message.content}] if message.content else []
            content = text + [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in message.tool_calls
            ]
        out.append({"role": message.role, "content": content})
    return out
