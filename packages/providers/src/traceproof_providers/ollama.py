"""Ollama's native API, for local inference."""

from __future__ import annotations

from typing import Any

from traceproof_providers.errors import InvalidResponse
from traceproof_providers.http import HttpProvider, token_count
from traceproof_providers.openai_compatible import check_count
from traceproof_providers.types import (
    Completion,
    CompletionRequest,
    Embeddings,
    Message,
    ToolRequest,
    Usage,
)


class OllamaProvider(HttpProvider):
    name = "ollama"

    def __init__(self, base_url: str = "http://localhost:11434", **options: Any) -> None:
        super().__init__(base_url, **options)

    def complete(self, request: CompletionRequest) -> Completion:
        system = [{"role": "system", "content": request.system}] if request.system else []
        options: dict[str, Any] = {"num_predict": request.max_output_tokens}
        if request.temperature is not None:
            options["temperature"] = request.temperature
        body: dict[str, Any] = {
            "model": request.model,
            "messages": system + [_message(m, request.messages) for m in request.messages],
            "stream": False,
            "options": options,
        }
        if request.json_schema:
            body["format"] = request.json_schema
        if request.tools:
            body["tools"] = [
                {"type": "function", "function": t.model_dump()} for t in request.tools
            ]
        data, latency = self._post("/api/chat", body)
        try:
            message = data["message"]
            calls = [
                ToolRequest(
                    id=c.get("id") or f"call_{i}",
                    name=c["function"]["name"],
                    arguments=c["function"].get("arguments") or {},
                )
                for i, c in enumerate(message.get("tool_calls") or [])
            ]
            length = data.get("done_reason") == "length"
            return Completion(
                text=message.get("content") or "",
                finish="length" if length else "tool_calls" if calls else "stop",
                model=data.get("model") or request.model,
                usage=Usage(
                    input_tokens=token_count(data.get("prompt_eval_count")),
                    output_tokens=token_count(data.get("eval_count")),
                ),
                tool_calls=[] if length else calls,
                latency_ms=latency,
            )
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            raise InvalidResponse(f"ollama: unexpected response: {exc!r}"[:500]) from exc

    def embed(self, model: str, texts: list[str]) -> Embeddings:
        data, _ = self._post("/api/embed", {"model": model, "input": texts})
        try:
            tokens = token_count(data.get("prompt_eval_count"))
            result = Embeddings(
                vectors=data["embeddings"], model=model, usage=Usage(input_tokens=tokens)
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"ollama: unexpected response: {exc!r}"[:500]) from exc
        return check_count(self.name, result, len(texts))


def _message(message: Message, history: list[Message]) -> dict[str, Any]:
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.role == "tool":
        names = {c.id: c.name for m in history for c in m.tool_calls}
        out["tool_name"] = names.get(message.tool_call_id or "", "unknown")
    if message.tool_calls:
        out["tool_calls"] = [
            {"function": {"name": c.name, "arguments": c.arguments}} for c in message.tool_calls
        ]
    return out
