"""The evaluation contract shared by evaluators, workers, reports and the API.

An evaluator returns exactly one of four outcomes. ``UNAVAILABLE`` is separate from
``FAILED`` on purpose: a metric whose ground truth is missing says nothing about
quality, so it must never count towards, or against, a pass rate.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Outcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIALLY_COMPLETED = "PARTIALLY_COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def is_terminal(self) -> bool:
        return self not in (JobStatus.QUEUED, JobStatus.RUNNING)


# Some metrics compare every item with every other, so lists need an end.
MAX_ITEMS = 1_000


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None


class RetrievedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    text: str = ""
    score: float | None = None


class Expectation(BaseModel):
    """Ground truth. ``None`` means "not labelled"; an empty list means "none expected"."""

    model_config = ConfigDict(extra="forbid")

    answer: str | None = None
    sources: list[str] | None = Field(default=None, max_length=MAX_ITEMS)
    tool_calls: list[ToolCall] | None = Field(default=None, max_length=MAX_ITEMS)
    should_refuse: bool | None = None
    json_schema: dict[str, Any] | None = None


class Observation(BaseModel):
    """What the application under test actually did."""

    model_config = ConfigDict(extra="forbid")

    output: str
    citations: list[str] = Field(default_factory=list, max_length=MAX_ITEMS)
    # None means retrieval was not recorded; [] means it ran and returned nothing.
    retrieved: list[RetrievedDocument] | None = Field(default=None, max_length=MAX_ITEMS)
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=MAX_ITEMS)
    refused: bool | None = None
    error: str | None = None


class EvaluationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    expected: Expectation = Field(default_factory=Expectation)
    observed: Observation


class EvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluator: str
    evaluator_version: str
    outcome: Outcome
    score: float | None = Field(default=None, ge=0.0, le=1.0, allow_inf_nan=False)
    threshold: float | None = None
    explanation: str
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    duration_ms: float = Field(default=0.0, ge=0.0)
    error: str | None = None
    cost_usd: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.outcome in (Outcome.UNAVAILABLE, Outcome.ERROR) and self.score is not None:
            raise ValueError(f"{self.outcome} results cannot carry a score")
        if (self.outcome is Outcome.ERROR) != (self.error is not None):
            raise ValueError("error must be set exactly when the outcome is ERROR")
        return self

    @property
    def passed(self) -> bool | None:
        """True or False for a measured result, None when nothing was measured."""
        if self.outcome is Outcome.PASSED:
            return True
        return False if self.outcome is Outcome.FAILED else None


def pass_rate(results: list[EvaluationResult]) -> float | None:
    """Passes over measured results; None when nothing was measured.

    Evaluator errors are excluded here and must be reported beside the rate.
    """
    measured = [r.passed for r in results if r.passed is not None]
    return sum(measured) / len(measured) if measured else None
