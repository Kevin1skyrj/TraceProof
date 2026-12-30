"""The provider contract. Nothing outside this package sees a vendor's wire format."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Finish = Literal["stop", "length", "tool_calls", "refusal", "schema_failed", "other"]


class _Value(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ToolRequest(_Value):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolSpec(_Value):
    name: str
    description: str
    parameters: dict[str, Any]


class Message(_Value):
    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolRequest] = Field(default_factory=list)
    tool_call_id: str | None = None
    is_error: bool = False
    # The vendor's own form of an assistant turn. Some APIs require it back unchanged.
    provider_content: Any = None


class CompletionRequest(_Value):
    model: str = Field(min_length=1)
    messages: list[Message] = Field(min_length=1)
    system: str | None = None
    # None leaves the choice to the provider. Some models reject any explicit value.
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=16_000, ge=1)
    json_schema: dict[str, Any] | None = None
    tools: list[ToolSpec] = Field(default_factory=list)


class Usage(_Value):
    """None means the provider did not report it. ``input_tokens`` includes cached tokens."""

    input_tokens: int | None = None
    output_tokens: int | None = None


class Completion(_Value):
    text: str
    finish: Finish
    model: str
    usage: Usage = Usage()
    tool_calls: list[ToolRequest] = Field(default_factory=list)
    latency_ms: float = 0.0
    provider_content: Any = None

    def as_message(self) -> Message:
        """This turn, ready to append to the conversation."""
        return Message(
            role="assistant",
            content=self.text,
            tool_calls=self.tool_calls,
            provider_content=self.provider_content,
        )


class Embeddings(_Value):
    vectors: list[list[float]]
    model: str
    usage: Usage = Usage()


class ChatProvider(Protocol):
    name: str

    def complete(self, request: CompletionRequest) -> Completion: ...


class EmbeddingProvider(Protocol):
    name: str

    def embed(self, model: str, texts: list[str]) -> Embeddings: ...
