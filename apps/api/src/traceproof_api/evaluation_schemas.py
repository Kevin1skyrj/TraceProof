"""Bodies for datasets, prompts, experiments and evaluations."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from traceproof_api.schemas import CleanObject, CleanStr, Name, Request, Response, clean
from traceproof_core.datasets import MAX_EXAMPLES, Example
from traceproof_core.experiments import LlmTarget, RecordedTarget, Retrieval
from traceproof_core.gates import EvaluatorConfig, GateResult
from traceproof_core.runs import Comparison
from traceproof_evaluators.runner import TargetOutput

CleanExample = Annotated[Example, BeforeValidator(clean)]


class DatasetVersionIn(Request):
    examples: list[CleanExample] = Field(min_length=1, max_length=MAX_EXAMPLES)
    note: CleanStr = Field(default="", max_length=2_000)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        if len({e.id for e in self.examples}) != len(self.examples):
            raise ValueError("example ids must be unique")
        return self


class DatasetIn(DatasetVersionIn):
    project_id: uuid.UUID | None = None
    name: Name
    description: CleanStr = Field(default="", max_length=2_000)


class DatasetVersionOut(Response):
    id: uuid.UUID
    version: int
    content_hash: str
    example_count: int
    note: str
    created_at: datetime


class DatasetOut(Response):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    versions: list[DatasetVersionOut]


class DatasetDetail(DatasetOut):
    examples: list[Example]
    total: int


class PromptIn(Request):
    project_id: uuid.UUID | None = None
    name: Name
    description: CleanStr = Field(default="", max_length=2_000)
    content: CleanStr = Field(min_length=1, max_length=100_000)


class PromptVersionIn(Request):
    content: CleanStr = Field(min_length=1, max_length=100_000)
    note: CleanStr = Field(default="", max_length=2_000)


class PromptVersionOut(Response):
    id: uuid.UUID
    version: int
    content: str
    variables: list[str]
    content_hash: str
    note: str
    created_at: datetime


class PromptOut(Response):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    latest: PromptVersionOut


class RenderIn(Request):
    variables: dict[str, Any] = Field(default_factory=dict)


class RenderOut(Response):
    text: str


class ExperimentIn(Request):
    project_id: uuid.UUID | None = None
    name: Name
    dataset_version_id: uuid.UUID
    prompt_version_id: uuid.UUID | None = None
    target: Annotated[LlmTarget | RecordedTarget, Field(discriminator="kind")]
    evaluators: list[EvaluatorConfig] = Field(min_length=1, max_length=50)
    retrieval: Retrieval = Retrieval()
    source: CleanStr = Field(default="not stated", max_length=200)
    notes: CleanObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.target.kind == "llm") != (self.prompt_version_id is not None):
            raise ValueError("prompt_version_id is required for llm targets and only for them")
        if len({e.name for e in self.evaluators}) != len(self.evaluators):
            raise ValueError("each evaluator can be listed once")
        return self


class JobOut(Response):
    id: uuid.UUID
    experiment_run_id: uuid.UUID
    status: str
    total_items: int
    completed_items: int
    failed_items: int
    attempts: int
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class RunOut(Response):
    id: uuid.UUID
    run_number: int
    created_at: datetime
    job: JobOut


class ExperimentOut(Response):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    dataset_version_id: uuid.UUID
    prompt_version_id: uuid.UUID | None
    config: dict[str, Any]
    config_hash: str
    created_at: datetime


class ExperimentListed(ExperimentOut):
    latest_run: RunOut | None


class ExperimentDetail(ExperimentOut):
    dataset_id: uuid.UUID
    dataset_name: str
    dataset_version: int
    prompt_id: uuid.UUID | None
    prompt_name: str | None
    prompt_version: int | None
    runs: list[RunOut]


CleanOutput = Annotated[TargetOutput, BeforeValidator(clean)]


class RunIn(Request):
    # Stored behind the experiment's id, in a column of 200 characters.
    idempotency_key: CleanStr | None = Field(default=None, min_length=1, max_length=160)
    outputs: dict[str, CleanOutput] | None = Field(
        default=None, description="Keyed by example id. Required for recorded targets."
    )


class EvaluationIn(RunIn):
    experiment_id: uuid.UUID


class ResultOut(Response):
    example_id: str
    evaluator: str
    evaluator_version: str
    outcome: str
    score: float | None
    threshold: float | None
    explanation: str
    evidence: list[Any]
    duration_ms: float
    error: str | None
    cost_usd: float | None


class EvaluationDetail(JobOut):
    results: list[ResultOut]
    total_results: int


class CaseOut(Response):
    """What the application answered for one example, with every evaluator's verdict on it."""

    example_id: str
    query: str
    category: str
    output: str
    error: str | None
    latency_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    results: list[ResultOut]


class CompareIn(Request):
    baseline_run_id: uuid.UUID
    candidate_run_id: uuid.UUID
    thresholds: dict[str, float] = Field(default_factory=dict)
    save: bool = Field(default=True, description="Keep the outcome as a regression report")


class CompareOut(Response):
    report_id: uuid.UUID | None
    passed: bool
    counts: dict[str, int]
    lost_measurements: int
    gates: list[GateResult]
    comparison: Comparison


class ReportOut(Response):
    id: uuid.UUID
    baseline_run_id: uuid.UUID
    candidate_run_id: uuid.UUID
    passed: bool
    gates: dict[str, Any]
    summary: dict[str, Any]
    created_at: datetime


class EvaluatorOut(Response):
    name: str
    version: str
    category: Literal["deterministic", "semantic", "judge", "rag", "agent"]
    description: str
    config_schema: dict[str, Any]
    calls_model: bool
    first_used_at: datetime | None = None
