"""The immutable description of an experiment."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from traceproof_core.runs import EvaluatorSpec


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LlmTarget(_Frozen):
    """The worker renders the prompt version for each example and calls the model."""

    kind: Literal["llm"] = "llm"
    provider: str = Field(min_length=1, max_length=50)
    model: str = Field(min_length=1, max_length=200)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int = Field(default=1_024, ge=1, le=128_000)
    # An answer containing this text counts as a refusal. Without it, refusals are unknown.
    refusal_marker: str | None = Field(default=None, min_length=1)


class RecordedTarget(_Frozen):
    """The application ran elsewhere and its outputs are uploaded with each run."""

    kind: Literal["recorded"] = "recorded"


class Retrieval(_Frozen):
    """Recorded so that runs can be compared by it. The application does the retrieving."""

    method: Literal["none", "keyword", "vector", "hybrid"] = "none"
    chunk_size: int | None = Field(default=None, ge=1)
    top_k: int | None = Field(default=None, ge=1)


class ExperimentConfig(_Frozen):
    target: Annotated[LlmTarget | RecordedTarget, Field(discriminator="kind")]
    evaluators: list[EvaluatorSpec] = Field(min_length=1)
    retrieval: Retrieval = Retrieval()
    source: str = Field(default="not stated", max_length=200)
    notes: dict[str, Any] = Field(default_factory=dict)
