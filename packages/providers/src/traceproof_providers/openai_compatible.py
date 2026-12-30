"""OpenAI's Chat Completions and Embeddings APIs, and servers that imitate them."""

from __future__ import annotations

import json
from typing import Any, Literal

from traceproof_providers.errors import InvalidResponse
from traceproof_providers.http import HttpProvider, token_count
from traceproof_providers.types import (
    Completion,
    CompletionRequest,
    Embeddings,
    Finish,
    Message,
    ToolRequest,
    Usage,
)

_FINISH: dict[str, Finish] = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_calls",
    "content_filter": "refusal",
}


class OpenAICompatibleProvider(HttpProvider):
    """``limit_field`` exists because many compatible servers only know the old name."""

    name = "openai"

    def __init__(
        self,
        api_key: str | None,
        base_url: str = "https://api.openai.com/v1",
        *,
        limit_field: Literal["max_completion_tokens", "max_tokens"] = ("max_completion_tokens"),
        **options: Any,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        super().__init__(base_url, headers=headers, **options)
        self._limit_field = limit_field

    def complete(self, request: CompletionRequest) -> Completion:
        system = [{"role": "system", "content": request.system}] if request.system else []
        body: dict[str, Any] = {
            "model": request.model,
            "messages": system + [_message(m) for m in request.messages],
            self._limit_field: request.max_output_tokens,
        }
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": request.json_schema, "strict": True},
            }
        if request.tools:
            body["tools"] = [
                {"type": "function", "function": t.model_dump()} for t in request.tools
            ]
        data, latency = self._post("chat/completions", body)
        try:
            choice = data["choices"][0]
            message = choice["message"]
            finish = _FINISH.get(choice["finish_reason"], "other")
            calls = [
                ToolRequest(
                    id=c["id"],
                    name=c["function"]["name"],
                    arguments=json.loads(c["function"]["arguments"] or "{}"),
                )
                for c in message.get("tool_calls") or []
                if finish == "tool_calls"
            ]
            refusal = message.get("refusal")
            usage = data.get("usage") or {}
            return Completion(
                text=refusal or message.get("content") or "",
                finish="refusal" if refusal else finish,
                model=data.get("model") or request.model,
                usage=Usage(
                    input_tokens=token_count(usage.get("prompt_tokens")),
                    output_tokens=token_count(usage.get("completion_tokens")),
                ),
                tool_calls=calls,
                latency_ms=latency,
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"{self.name}: unexpected response: {exc!r}"[:500]) from exc

    def embed(self, model: str, texts: list[str]) -> Embeddings:
        data, _ = self._post("embeddings", {"model": model, "input": texts})
        try:
            rows = sorted(data["data"], key=lambda row: row["index"])
            vectors = [row["embedding"] for row in rows]
            tokens = token_count((data.get("usage") or {}).get("prompt_tokens"))
            result = Embeddings(vectors=vectors, model=model, usage=Usage(input_tokens=tokens))
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"{self.name}: unexpected response: {exc!r}"[:500]) from exc
        return check_count(self.name, result, len(texts))


def check_count(name: str, result: Embeddings, expected: int) -> Embeddings:
    if len(result.vectors) != expected:
        raise InvalidResponse(f"{name}: got {len(result.vectors)} vectors for {expected} texts")
    return result


def _message(message: Message) -> dict[str, Any]:
    if message.role == "tool":
        return {"role": "tool", "tool_call_id": message.tool_call_id, "content": message.content}
    out: dict[str, Any] = {"role": message.role, "content": message.content}
    if message.tool_calls:
        out["tool_calls"] = [
            {
                "id": c.id,
                "type": "function",
                "function": {"name": c.name, "arguments": json.dumps(c.arguments)},
            }
            for c in message.tool_calls
        ]
    return out
