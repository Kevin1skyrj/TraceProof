"""Adapters against stubbed HTTP. These check our reading of each API, not the live APIs."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from traceproof_providers import (
    AnthropicProvider,
    CompletionRequest,
    GeminiProvider,
    HashingEmbedder,
    Message,
    OllamaProvider,
    OpenAICompatibleProvider,
    ToolSpec,
)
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

SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
TOOL = ToolSpec(name="lookup", description="Find", parameters=SCHEMA)

ANTHROPIC = {
    "model": "m",
    "stop_reason": "tool_use",
    "content": [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "text", "text": "Looking."},
        {"type": "tool_use", "id": "c1", "name": "lookup", "input": {"id": 1}},
    ],
    "usage": {"input_tokens": 5, "cache_read_input_tokens": 7, "output_tokens": 3},
}
OPENAI = {
    "model": "m",
    "choices": [
        {
            "finish_reason": "tool_calls",
            "message": {
                "content": "Looking.",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "lookup", "arguments": '{"id": 1}'}}
                ],
            },
        }
    ],
    "usage": {"prompt_tokens": 12, "completion_tokens": 3},
}
GEMINI = {
    "modelVersion": "m",
    "candidates": [
        {
            "finishReason": "STOP",
            "content": {
                "parts": [
                    {"text": "hidden", "thought": True},
                    {"text": "Looking."},
                    {"functionCall": {"id": "c1", "name": "lookup", "args": {"id": 1}}},
                ]
            },
        }
    ],
    "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 2, "thoughtsTokenCount": 1},
}
OLLAMA = {
    "model": "m",
    "done_reason": "stop",
    "message": {
        "content": "Looking.",
        "tool_calls": [{"id": "c1", "function": {"name": "lookup", "arguments": {"id": 1}}}],
    },
    "prompt_eval_count": 12,
    "eval_count": 3,
}
ALL = {
    "anthropic": (lambda **o: AnthropicProvider("key", **o), ANTHROPIC),
    "openai": (lambda **o: OpenAICompatibleProvider("key", **o), OPENAI),
    "gemini": (lambda **o: GeminiProvider("key", **o), GEMINI),
    "ollama": (lambda **o: OllamaProvider(**o), OLLAMA),
}


class Stub:
    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

    def provider(self, name: str) -> Any:
        return ALL[name][0](transport=httpx.MockTransport(self), sleep=self.sleeps.append)

    def body(self, index: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[index].content)


def ask(**extra: Any) -> CompletionRequest:
    return CompletionRequest(
        **{"model": "m", "messages": [Message(role="user", content="hi")]} | extra
    )


@pytest.mark.parametrize("name", ALL)
def test_every_adapter_returns_the_same_shape(name) -> None:
    result = Stub(ALL[name][1]).provider(name).complete(ask(tools=[TOOL]))
    assert (result.text, result.finish, result.model) == ("Looking.", "tool_calls", "m")
    [call] = result.tool_calls
    assert (call.id, call.name, call.arguments) == ("c1", "lookup", {"id": 1})
    assert (result.usage.input_tokens, result.usage.output_tokens) == (12, 3)


@pytest.mark.parametrize("name", ALL)
def test_missing_usage_is_unknown_and_not_zero(name) -> None:
    keys = {"usage", "usageMetadata", "prompt_eval_count", "eval_count"}
    reply = {k: v for k, v in ALL[name][1].items() if k not in keys}
    usage = Stub(reply).provider(name).complete(ask()).usage
    assert (usage.input_tokens, usage.output_tokens) == (None, None)


@pytest.mark.parametrize("name", ALL)
@pytest.mark.parametrize("reply", [{}, {"choices": []}, httpx.Response(200, text="<html>"), []])
def test_malformed_replies_are_invalid_responses(name, reply) -> None:
    with pytest.raises(InvalidResponse):
        Stub(reply).provider(name).complete(ask())


@pytest.mark.parametrize(
    ("reply", "error", "attempts"),
    [
        (httpx.Response(401, json={"error": {"message": "bad key"}}), AuthenticationFailed, 1),
        (httpx.Response(400, json={"error": "nope"}), InvalidRequest, 1),
        (httpx.Response(429), RateLimited, 3),
        (httpx.Response(529), ProviderUnavailable, 3),
        (httpx.ReadTimeout("slow"), ProviderTimeout, 3),
        (httpx.ConnectError("down"), ProviderUnavailable, 3),
        (httpx.Response(302, headers={"location": "http://evil.test"}), InvalidRequest, 1),
    ],
)
def test_errors_are_classified_and_retried_only_when_useful(reply, error, attempts) -> None:
    stub = Stub(reply)
    with pytest.raises(error):
        stub.provider("anthropic").complete(ask())
    assert len(stub.requests) == attempts


def test_replies_about_the_operators_account_stay_private() -> None:
    def problem(status: int) -> str:
        reply = httpx.Response(status, json={"error": {"message": "org-123 has no credit"}})
        with pytest.raises(ProviderError) as error:
            Stub(reply).provider("openai").complete(ask())
        return str(error.value)

    assert "org-123" not in problem(401) + problem(429) + problem(500)
    assert "org-123" in problem(400), "a complaint about the request helps its author"


def test_retry_after_is_honoured_unless_it_would_block_a_worker() -> None:
    stub = Stub(httpx.Response(429, headers={"retry-after": "7"}), ANTHROPIC)
    stub.provider("anthropic").complete(ask())
    assert stub.sleeps == [7]
    stub = Stub(httpx.Response(429, headers={"retry-after": "600"}))
    with pytest.raises(RateLimited) as caught:
        stub.provider("anthropic").complete(ask())
    assert (caught.value.retry_after, stub.sleeps) == (600, [])


def test_anthropic_request() -> None:
    stub = Stub(ANTHROPIC)
    stub.provider("anthropic").complete(ask(system="s", json_schema=SCHEMA, tools=[TOOL]))
    request, body = stub.requests[0], stub.body()
    assert request.url.path == "/v1/messages"
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert request.headers["x-api-key"] == "key"
    assert body["system"] == "s"
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert body["tools"][0]["input_schema"] == SCHEMA
    assert "temperature" not in body


def test_anthropic_refuses_a_temperature_instead_of_ignoring_it() -> None:
    stub = Stub(ANTHROPIC)
    with pytest.raises(UnsupportedFeature):
        stub.provider("anthropic").complete(ask(temperature=0))
    assert stub.requests == []


@pytest.mark.parametrize(
    ("reason", "finish"),
    [
        ("max_tokens", "length"),
        ("refusal", "refusal"),
        ("schema_enforcement_failed", "schema_failed"),
    ],
)
def test_anthropic_never_returns_tool_calls_from_an_unfinished_turn(reason, finish) -> None:
    result = Stub(ANTHROPIC | {"stop_reason": reason}).provider("anthropic").complete(ask())
    assert (result.finish, result.tool_calls) == (finish, [])


def test_anthropic_tool_loop_replays_the_turn_and_groups_results() -> None:
    stub = Stub(ANTHROPIC)
    provider = stub.provider("anthropic")
    first = provider.complete(ask())
    results = [
        Message(role="tool", tool_call_id="c1", content="one"),
        Message(role="tool", tool_call_id="c2", content="two", is_error=True),
    ]
    provider.complete(ask(messages=[*ask().messages, first.as_message(), *results]))
    sent = stub.body()["messages"]
    assert sent[1]["content"] == ANTHROPIC["content"]  # with its thinking block
    assert [r["is_error"] for r in sent[2]["content"]] == [False, True]
    assert len(sent) == 3


@pytest.mark.parametrize("name", ["openai", "gemini", "ollama"])
def test_tool_results_return_to_the_call_they_answer(name) -> None:
    stub = Stub(ALL[name][1])
    provider = stub.provider(name)
    first = provider.complete(ask())
    result = Message(role="tool", tool_call_id=first.tool_calls[0].id, content="found")
    provider.complete(ask(messages=[*ask().messages, first.as_message(), result]))
    body = stub.body()
    if name == "gemini":
        assert body["contents"][1]["role"] == "model"
        answer = {"name": "lookup", "response": {"result": "found"}}
        assert body["contents"][2]["parts"] == [{"functionResponse": answer}]
        return
    call, answer = body["messages"][1:]
    assert call["tool_calls"][0]["function"]["name"] == "lookup"
    key, value = ("tool_call_id", "c1") if name == "openai" else ("tool_name", "lookup")
    assert (answer["role"], answer["content"], answer[key]) == ("tool", "found", value)


def test_gemini_accepts_a_conversation_started_by_another_provider() -> None:
    stub = Stub(ANTHROPIC, GEMINI)
    turn = stub.provider("anthropic").complete(ask()).as_message()
    results = [
        Message(role="tool", tool_call_id="c1", content="one"),
        Message(role="tool", tool_call_id="c1", content="two", is_error=True),
    ]
    stub.provider("gemini").complete(ask(messages=[*ask().messages, turn, *results]))
    _, model, answers = stub.body()["contents"]
    assert model["parts"][1] == {"functionCall": {"name": "lookup", "args": {"id": 1}}}
    assert [list(p["functionResponse"]["response"]) for p in answers["parts"]] == [
        ["result"],
        ["error"],
    ]


def test_openai_request_and_refusal() -> None:
    stub = Stub(OPENAI)
    stub.provider("openai").complete(ask(system="s", temperature=0, json_schema=SCHEMA))
    body = stub.body()
    assert str(stub.requests[0].url) == "https://api.openai.com/v1/chat/completions"
    assert body["messages"][0] == {"role": "system", "content": "s"}
    assert (body["temperature"], body["max_completion_tokens"]) == (0, 16_000)
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    message = {"content": None, "refusal": "I cannot help."}
    refused = {"choices": [{"finish_reason": "stop", "message": message}]}
    result = Stub(refused).provider("openai").complete(ask())
    assert (result.finish, result.text) == ("refusal", "I cannot help.")


def test_gemini_request_and_blocked_prompt() -> None:
    stub = Stub(GEMINI)
    stub.provider("gemini").complete(ask(model="a/../b", system="s", json_schema=SCHEMA))
    request = stub.requests[0]
    assert "key" not in str(request.url)
    assert request.url.raw_path.endswith(b"/models/a%2F..%2Fb:generateContent")
    assert stub.body()["generationConfig"]["responseJsonSchema"] == SCHEMA
    blocked = Stub({"promptFeedback": {"blockReason": "SAFETY"}}).provider("gemini")
    assert blocked.complete(ask()).finish == "refusal"


def test_ollama_request() -> None:
    stub = Stub(OLLAMA)
    stub.provider("ollama").complete(ask(temperature=0, json_schema=SCHEMA))
    body = stub.body()
    assert (body["stream"], body["format"]) == (False, SCHEMA)
    assert body["options"] == {"num_predict": 16_000, "temperature": 0}


@pytest.mark.parametrize(
    ("name", "reply"),
    [
        ("openai", {"data": [{"index": 1, "embedding": [2]}, {"index": 0, "embedding": [1]}]}),
        ("gemini", {"embeddings": [{"values": [1]}, {"values": [2]}]}),
        ("ollama", {"embeddings": [[1], [2]]}),
    ],
)
def test_embeddings_keep_input_order_and_count(name, reply) -> None:
    provider = Stub(reply).provider(name)
    assert provider.embed("m", ["a", "b"]).vectors == [[1], [2]]
    with pytest.raises(InvalidResponse, match="vectors"):
        provider.embed("m", ["a", "b", "c"])


def test_offline_embeddings_are_stable_across_processes() -> None:
    [vector] = HashingEmbedder(8).embed("hash", ["Card fee"]).vectors
    assert sum(v * v for v in vector) == pytest.approx(1)
    assert vector == HashingEmbedder(8).embed("hash", ["card  FEE!"]).vectors[0]
    # A fixed value: Python's own hash() would change it on every run.
    assert [round(v, 3) for v in vector] == EXPECTED_VECTOR


EXPECTED_VECTOR = [-0.598, 0.0, 0.797, 0.085, 0.0, 0.0, 0.0, 0.0]
