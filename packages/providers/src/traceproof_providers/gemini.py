"""Google Gemini API (``generateContent`` and ``batchEmbedContents``)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from traceproof_providers.errors import InvalidResponse
from traceproof_providers.http import HttpProvider, token_count, total
from traceproof_providers.openai_compatible import check_count
from traceproof_providers.types import (
    Completion,
    CompletionRequest,
    Embeddings,
    Finish,
    Message,
    ToolRequest,
    Usage,
)

_BLOCKED = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}


class GeminiProvider(HttpProvider):
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        **options: Any,
    ) -> None:
        # A header keeps the key out of URLs, which end up in logs.
        super().__init__(base_url, headers={"x-goog-api-key": api_key}, **options)

    def complete(self, request: CompletionRequest) -> Completion:
        config: dict[str, Any] = {"maxOutputTokens": request.max_output_tokens}
        if request.temperature is not None:
            config["temperature"] = request.temperature
        if request.json_schema:
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = request.json_schema
        body: dict[str, Any] = {
            "contents": _contents(request.messages),
            "generationConfig": config,
        }
        if request.system:
            body["systemInstruction"] = {"parts": [{"text": request.system}]}
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parametersJsonSchema": t.parameters,
                        }
                        for t in request.tools
                    ]
                }
            ]
        path = f"models/{quote(request.model, safe='')}:generateContent"
        data, latency = self._post(path, body)
        try:
            usage = data.get("usageMetadata") or {}
            reported = Usage(
                input_tokens=token_count(usage.get("promptTokenCount")),
                # Thinking tokens are billed as output but are counted separately.
                output_tokens=total(
                    token_count(usage.get("candidatesTokenCount")),
                    token_count(usage.get("thoughtsTokenCount")),
                ),
            )
            if (data.get("promptFeedback") or {}).get("blockReason"):
                return Completion(
                    text="",
                    finish="refusal",
                    model=request.model,
                    usage=reported,
                    latency_ms=latency,
                )
            candidate = data["candidates"][0]
            content = candidate.get("content") or {}
            parts = content.get("parts") or []
            calls = [
                ToolRequest(
                    id=p["functionCall"].get("id") or f"call_{i}",
                    name=p["functionCall"]["name"],
                    arguments=p["functionCall"].get("args") or {},
                )
                for i, p in enumerate(parts)
                if "functionCall" in p
            ]
            return Completion(
                text="".join(p["text"] for p in parts if "text" in p and not p.get("thought")),
                finish=_finish(candidate.get("finishReason"), bool(calls)),
                model=data.get("modelVersion") or request.model,
                usage=reported,
                tool_calls=calls,
                latency_ms=latency,
                provider_content={"gemini": content},
            )
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise InvalidResponse(f"gemini: unexpected response: {exc!r}"[:500]) from exc

    def embed(self, model: str, texts: list[str]) -> Embeddings:
        name = f"models/{model}"
        requests = [{"model": name, "content": {"parts": [{"text": t}]}} for t in texts]
        path = f"models/{quote(model, safe='')}:batchEmbedContents"
        data, _ = self._post(path, {"requests": requests})
        try:
            vectors = [row["values"] for row in data["embeddings"]]
            result = Embeddings(vectors=vectors, model=model)
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidResponse(f"gemini: unexpected response: {exc!r}"[:500]) from exc
        return check_count(self.name, result, len(texts))


def _finish(reason: str | None, has_calls: bool) -> Finish:
    if reason == "STOP":
        return "tool_calls" if has_calls else "stop"
    if reason == "MAX_TOKENS":
        return "length"
    return "refusal" if reason in _BLOCKED else "other"


def _contents(messages: list[Message]) -> list[dict[str, Any]]:
    names = {c.id: c.name for m in messages for c in m.tool_calls}
    out: list[dict[str, Any]] = []
    for message in messages:
        native = message.provider_content
        if message.role == "tool":
            key = "error" if message.is_error else "result"
            response = {
                "name": names.get(message.tool_call_id or "", "unknown"),
                "response": {key: message.content},
            }
            part = {"functionResponse": response}
            if out and out[-1]["role"] == "user" and "functionResponse" in out[-1]["parts"][0]:
                out[-1]["parts"].append(part)
            else:
                out.append({"role": "user", "parts": [part]})
        elif isinstance(native, dict) and "gemini" in native:
            out.append({"role": "model", "parts": native["gemini"].get("parts") or []})
        else:
            parts: list[dict[str, Any]] = [{"text": message.content}] if message.content else []
            parts += [
                {"functionCall": {"name": c.name, "args": c.arguments}} for c in message.tool_calls
            ]
            role = "model" if message.role == "assistant" else "user"
            out.append({"role": role, "parts": parts or [{"text": ""}]})
    return out
