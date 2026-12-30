import pytest
from pydantic import ValidationError

from traceproof_core.evaluation import EvaluationResult, JobStatus, Outcome, pass_rate


def result(outcome: Outcome, **extra) -> EvaluationResult:
    return EvaluationResult(
        evaluator="e", evaluator_version="1", outcome=outcome, explanation="", **extra
    )


def test_pass_rate_ignores_unmeasured_results() -> None:
    results = [
        result(Outcome.PASSED, score=1),
        result(Outcome.FAILED, score=0),
        result(Outcome.UNAVAILABLE),
        result(Outcome.ERROR, error="Timeout"),
    ]
    assert pass_rate(results) == 0.5


def test_pass_rate_is_unknown_when_nothing_was_measured() -> None:
    assert pass_rate([]) is None
    assert pass_rate([result(Outcome.UNAVAILABLE)]) is None


@pytest.mark.parametrize(
    ("outcome", "extra"),
    [
        (Outcome.UNAVAILABLE, {"score": 0.0}),
        (Outcome.ERROR, {"score": 0.0, "error": "x"}),
        (Outcome.ERROR, {}),
        (Outcome.PASSED, {"error": "x"}),
        (Outcome.PASSED, {"score": 1.1}),
        (Outcome.PASSED, {"score": float("nan")}),
    ],
)
def test_contradictory_results_are_rejected(outcome: Outcome, extra: dict) -> None:
    with pytest.raises(ValidationError):
        result(outcome, **extra)


def test_only_queued_and_running_jobs_can_still_change() -> None:
    assert {s for s in JobStatus if not s.is_terminal} == {JobStatus.QUEUED, JobStatus.RUNNING}
