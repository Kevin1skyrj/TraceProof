"""Results of one evaluation run, and the comparison of two."""

from __future__ import annotations

import math
from collections.abc import Sequence
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from traceproof_core.evaluation import EvaluationResult, Outcome, pass_rate
from traceproof_core.pricing import total_or_unknown


class IncompatibleRuns(ValueError):
    """Comparing these runs would attribute a change to the wrong cause."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluatorSpec(_Model):
    name: str
    version: str
    config: dict[str, Any] = Field(default_factory=dict)


class CaseRun(_Model):
    example_id: str
    query: str
    category: str = "uncategorized"
    output: str
    error: str | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    results: list[EvaluationResult]

    @property
    def passed(self) -> bool | None:
        """One failure fails the case. An evaluator error leaves a clean case undecided."""
        outcomes = {r.outcome for r in self.results}
        if self.error is not None or Outcome.FAILED in outcomes:
            return False
        if Outcome.ERROR in outcomes or Outcome.PASSED not in outcomes:
            return None
        return True


class Run(_Model):
    name: str
    dataset: str
    dataset_hash: str
    # What the numbers were measured on, for example "synthetic fixture". Shown in reports.
    source: str
    config: dict[str, Any] = Field(default_factory=dict)
    evaluators: list[EvaluatorSpec]
    cases: list[CaseRun] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_cases(self) -> Run:
        if len({c.example_id for c in self.cases}) != len(self.cases):
            raise ValueError("example ids must be unique within a run")
        return self


class EvaluatorSummary(_Model):
    passed: int
    failed: int
    unavailable: int
    errors: int
    pass_rate: float | None
    mean_score: float | None


class RunSummary(_Model):
    cases: int
    passed: int
    failed: int
    undecided: int
    pass_rate: float | None
    evaluators: dict[str, EvaluatorSummary]
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    latency_p99_ms: float | None
    # Unknown when any case did not report it.
    total_cost_usd: float | None
    mean_cost_usd: float | None
    total_input_tokens: int | None
    total_output_tokens: int | None


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest rank: the smallest value with at least q percent of values at or below it."""
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(q / 100 * len(values)) - 1)]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(run: Run) -> RunSummary:
    by_name: dict[str, list[EvaluationResult]] = {spec.name: [] for spec in run.evaluators}
    for case in run.cases:
        for result in case.results:
            by_name.setdefault(result.evaluator, []).append(result)
    evaluators = {}
    for name, results in sorted(by_name.items()):
        count = {o: sum(r.outcome is o for r in results) for o in Outcome}
        evaluators[name] = EvaluatorSummary(
            passed=count[Outcome.PASSED],
            failed=count[Outcome.FAILED],
            unavailable=count[Outcome.UNAVAILABLE],
            errors=count[Outcome.ERROR],
            pass_rate=pass_rate(results),
            mean_score=_mean([r.score for r in results if r.score is not None]),
        )
    verdicts = [c.passed for c in run.cases]
    passed, failed = verdicts.count(True), verdicts.count(False)
    latencies = [c.latency_ms for c in run.cases if c.latency_ms is not None]
    costs = [c.cost_usd for c in run.cases]
    known = [c for c in costs if c is not None]
    total_cost = math.fsum(known) if len(known) == len(costs) else None
    return RunSummary(
        cases=len(run.cases),
        passed=passed,
        failed=failed,
        undecided=len(verdicts) - passed - failed,
        pass_rate=passed / (passed + failed) if passed + failed else None,
        evaluators=evaluators,
        latency_p50_ms=percentile(latencies, 50),
        latency_p95_ms=percentile(latencies, 95),
        latency_p99_ms=percentile(latencies, 99),
        total_cost_usd=total_cost,
        mean_cost_usd=None if total_cost is None else total_cost / len(costs),
        total_input_tokens=total_or_unknown(c.input_tokens for c in run.cases),
        total_output_tokens=total_or_unknown(c.output_tokens for c in run.cases),
    )


class Change(StrEnum):
    REGRESSION = "regression"
    FAILING = "failing"
    FIXED = "fixed"
    UNDECIDED = "undecided"
    PASSING = "passing"


class CaseComparison(_Model):
    example_id: str
    query: str
    category: str
    change: Change
    baseline: CaseRun
    candidate: CaseRun
    # Evaluators that went from pass to fail, even if the case already failed for others.
    newly_failing: list[str]
    newly_passing: list[str]
    # Measured on the baseline but not on the candidate, which can hide a regression.
    lost: list[str]


class Comparison(_Model):
    baseline: Run
    candidate: Run
    baseline_summary: RunSummary
    candidate_summary: RunSummary
    cases: list[CaseComparison]

    def count(self, change: Change) -> int:
        return sum(c.change is change for c in self.cases)

    @property
    def lost_measurements(self) -> int:
        return sum(len(c.lost) for c in self.cases)


def _classify(before: bool | None, after: bool | None) -> Change:
    if before is None or after is None:
        # A failure is still a failure when there is nothing to compare it with.
        return Change.FAILING if after is False else Change.UNDECIDED
    if after:
        return Change.PASSING if before else Change.FIXED
    return Change.REGRESSION if before else Change.FAILING


def _check_compatible(baseline: Run, candidate: Run) -> None:
    if baseline.dataset_hash != candidate.dataset_hash:
        raise IncompatibleRuns("The runs used different dataset contents")
    if {c.example_id for c in baseline.cases} != {c.example_id for c in candidate.cases}:
        raise IncompatibleRuns("The runs cover different examples")
    before = {e.name: e for e in baseline.evaluators}
    after = {e.name: e for e in candidate.evaluators}
    different = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    if different:
        raise IncompatibleRuns(f"The runs used different evaluators: {', '.join(different)}")


def compare(baseline: Run, candidate: Run) -> Comparison:
    _check_compatible(baseline, candidate)
    after_by_id = {c.example_id: c for c in candidate.cases}
    cases = []
    for before in baseline.cases:
        after = after_by_id[before.example_id]
        old = {r.evaluator: r.passed for r in before.results}
        new = {r.evaluator: r.passed for r in after.results}
        cases.append(
            CaseComparison(
                example_id=before.example_id,
                query=before.query,
                category=before.category,
                change=_classify(before.passed, after.passed),
                baseline=before,
                candidate=after,
                newly_failing=sorted(n for n in new if old.get(n) is True and new[n] is False),
                newly_passing=sorted(n for n in new if old.get(n) is False and new[n] is True),
                lost=sorted(n for n in old if old[n] is not None and new.get(n) is None),
            )
        )
    order = list(Change)
    cases.sort(key=lambda c: (order.index(c.change), c.example_id))
    return Comparison(
        baseline=baseline,
        candidate=candidate,
        baseline_summary=summarize(baseline),
        candidate_summary=summarize(candidate),
        cases=cases,
    )
