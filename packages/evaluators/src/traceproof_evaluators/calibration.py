"""Measures how far a judge can be trusted, against labels and against itself."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators.base import Evaluator


@dataclass(frozen=True)
class LabelledCase:
    id: str
    case: EvaluationInput
    should_pass: bool


@dataclass(frozen=True)
class CalibrationReport:
    cases: int
    repeats: int
    # Share of cases on which every measured run gave the same verdict.
    self_consistency: float | None
    # Majority verdict compared with the label.
    accuracy: float | None
    cohens_kappa: float | None
    false_passes: list[str] = field(default_factory=list)
    false_failures: list[str] = field(default_factory=list)
    unstable: list[str] = field(default_factory=list)
    # Runs that gave no verdict. They count nowhere else, so always report them.
    unmeasured_runs: int = 0


def cohens_kappa(a: Sequence[bool], b: Sequence[bool]) -> float | None:
    """(observed - chance) / (1 - chance). None when chance agreement is already 1."""
    n = len(a)
    if n == 0:
        return None
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    p, q = sum(a) / n, sum(b) / n
    chance = p * q + (1 - p) * (1 - q)
    return None if chance == 1 else (observed - chance) / (1 - chance)


def calibrate(
    judge: Evaluator, labelled: Sequence[LabelledCase], repeats: int = 3
) -> CalibrationReport:
    if repeats < 1 or repeats % 2 == 0:
        raise ValueError("repeats must be odd, so that a majority exists")
    verdicts, labels, unstable, wrong = [], [], [], []
    unmeasured = 0
    for item in labelled:
        runs = [judge.evaluate(item.case).passed for _ in range(repeats)]
        measured = [r for r in runs if r is not None]
        unmeasured += len(runs) - len(measured)
        if not measured:
            continue
        # A tie, possible after errors, counts as a failure.
        verdict = sum(measured) * 2 > len(measured)
        if len(Counter(measured)) > 1:
            unstable.append(item.id)
        if verdict != item.should_pass:
            wrong.append((item.id, verdict))
        verdicts.append(verdict)
        labels.append(item.should_pass)
    n = len(verdicts)
    return CalibrationReport(
        cases=len(labelled),
        repeats=repeats,
        self_consistency=1 - len(unstable) / n if n else None,
        accuracy=1 - len(wrong) / n if n else None,
        cohens_kappa=cohens_kappa(verdicts, labels),
        false_passes=[i for i, verdict in wrong if verdict],
        false_failures=[i for i, verdict in wrong if not verdict],
        unstable=unstable,
        unmeasured_runs=unmeasured,
    )
