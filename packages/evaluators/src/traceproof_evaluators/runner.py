"""Runs a target over a dataset and evaluates every output."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any

from pydantic import Field

from traceproof_core.datasets import Example, content_hash
from traceproof_core.evaluation import (
    EvaluationInput,
    EvaluationResult,
    Expectation,
    Observation,
    Outcome,
)
from traceproof_core.runs import CaseRun, EvaluatorSpec, Run
from traceproof_evaluators.base import Evaluator


class TargetOutput(Observation):
    """What an application returns for one example. Leave unknown usage as None."""

    latency_ms: float | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    # The id that the SDK gave the trace, which links results to it on the server.
    trace_id: str | None = Field(default=None, max_length=64)


Target = Callable[[Example], TargetOutput | dict[str, Any] | str]


def call_target(target: Target, example: Example) -> TargetOutput:
    """A crash becomes a failed case, so one bad example does not end the run."""
    # The answers stay behind: a target that could read them could pass by copying them.
    visible = example.model_copy(update={"expected": Expectation(), "criteria": []})
    started = perf_counter()
    try:
        raw = target(visible)
        output = (
            TargetOutput(output=raw) if isinstance(raw, str) else TargetOutput.model_validate(raw)
        )
    except Exception as exc:
        output = TargetOutput(output="", error=type(exc).__name__)
    if output.latency_ms is None:
        output = output.model_copy(update={"latency_ms": (perf_counter() - started) * 1_000})
    return output


def evaluate_output(
    example: Example, output: TargetOutput, evaluators: Sequence[Evaluator]
) -> CaseRun:
    observed = Observation.model_validate(output.model_dump(include=set(Observation.model_fields)))
    case = EvaluationInput(query=example.query, expected=example.expected, observed=observed)
    results = [
        evaluator.evaluate(case)
        if output.error is None and (not example.criteria or evaluator.name in example.criteria)
        else _skipped(evaluator, output.error)
        for evaluator in evaluators
    ]
    return CaseRun(
        example_id=example.id,
        query=example.query,
        category=example.category,
        output=output.output,
        error=output.error,
        latency_ms=output.latency_ms,
        input_tokens=output.input_tokens,
        output_tokens=output.output_tokens,
        cost_usd=output.cost_usd,
        results=results,
    )


def _skipped(evaluator: Evaluator, error: str | None) -> EvaluationResult:
    reason = "The application failed" if error else "Not one of the criteria for this case"
    return EvaluationResult(
        evaluator=evaluator.name,
        evaluator_version=evaluator.version,
        outcome=Outcome.UNAVAILABLE,
        threshold=evaluator.threshold,
        explanation=reason,
    )


def run_dataset(
    examples: Sequence[Example],
    produce: Callable[[Example], TargetOutput],
    evaluators: Sequence[Evaluator],
    *,
    name: str,
    dataset: str,
    source: str,
    config: dict[str, Any] | None = None,
    concurrency: int = 4,
) -> Run:
    """Results keep the order of the dataset, whatever order they finish in."""
    known = {e.name for e in evaluators}
    unknown = sorted({c for e in examples for c in e.criteria} - known)
    if unknown:
        raise ValueError(f"The dataset needs evaluators that are not set up: {', '.join(unknown)}")
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        cases = list(pool.map(lambda e: evaluate_output(e, produce(e), evaluators), examples))
    specs = [
        EvaluatorSpec(name=e.name, version=e.version, config=e.model_dump(mode="json"))
        for e in evaluators
    ]
    return Run(
        name=name,
        dataset=dataset,
        dataset_hash=content_hash(examples),
        source=source,
        config=config or {},
        evaluators=specs,
        cases=cases,
    )
