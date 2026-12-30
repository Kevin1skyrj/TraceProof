"""The evaluator interface.

An evaluator is an immutable Pydantic model: its fields are its configuration, so a stored
experiment can be validated and rebuilt exactly. Subclasses implement ``measure``. Timing,
thresholds and error capture live here, so they behave the same for every metric.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from traceproof_core.evaluation import EvaluationInput, EvaluationResult, Outcome
from traceproof_providers.types import ChatProvider, EmbeddingProvider, Usage

Category = Literal["deterministic", "semantic", "judge", "rag", "agent"]


class Unavailable(Exception):
    """The metric is undefined for this case, usually because ground truth is missing."""


@dataclass(frozen=True)
class Resources:
    """What model-based evaluators need at run time. Never part of stored configuration."""

    chat: Callable[[str], ChatProvider]
    embedding: Callable[[str], EmbeddingProvider]
    # (provider, model, usage) to USD, or None when the price or the usage is unknown.
    price: Callable[[str, str, Usage], float | None] = lambda provider, model, usage: None
    # Produces the answers under test. Defaults to ``chat``; offline mode needs another one.
    generator: Callable[[str], ChatProvider] | None = None


@dataclass(frozen=True)
class Measurement:
    score: float
    explanation: str
    evidence: list[dict[str, Any]] = field(default_factory=list)
    cost_usd: float | None = None


class Evaluator(BaseModel, ABC):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: ClassVar[str]
    # Raise this whenever the same input could get a different score.
    version: ClassVar[str] = "1"
    category: ClassVar[Category]

    threshold: float = Field(default=1.0, ge=0.0, le=1.0)
    _resources: Resources | None = PrivateAttr(default=None)

    def bind(self, resources: Resources) -> Self:
        bound = self.model_copy()
        bound._resources = resources
        return bound

    @property
    def resources(self) -> Resources:
        if self._resources is None:
            raise RuntimeError(f"{self.name} calls a model; bind resources before evaluating")
        return self._resources

    @abstractmethod
    def measure(self, case: EvaluationInput) -> Measurement:
        """Return a score from 0 to 1, or raise ``Unavailable``."""

    def evaluate(self, case: EvaluationInput) -> EvaluationResult:
        started = perf_counter()
        outcome, score, evidence, error, cost = Outcome.ERROR, None, [], None, None
        try:
            measured = self.measure(case)
            score, evidence, cost = measured.score, measured.evidence, measured.cost_usd
            explanation = measured.explanation
            # Tolerates rounding, so 0.1 + 0.2 still meets a threshold of 0.3.
            outcome = Outcome.PASSED if score >= self.threshold - 1e-9 else Outcome.FAILED
        except Unavailable as exc:
            outcome, explanation = Outcome.UNAVAILABLE, str(exc)
        except Exception as exc:
            error = type(exc).__name__
            cost = getattr(exc, "cost_usd", None)  # failed attempts are still billed
            explanation = f"The evaluator failed: {exc}"[:1_000]
        return EvaluationResult(
            evaluator=self.name,
            evaluator_version=self.version,
            outcome=outcome,
            score=score,
            threshold=self.threshold,
            explanation=explanation,
            evidence=evidence,
            duration_ms=(perf_counter() - started) * 1_000,
            error=error,
            cost_usd=cost,
        )


def required[T](value: T | None, what: str) -> T:
    if value is None:
        raise Unavailable(f"{what} is not available for this case")
    return value


def f1(expected: int, actual: int, shared: int) -> float:
    """Harmonic mean of precision and recall; 1.0 when nothing was expected or given."""
    return 1.0 if expected + actual == 0 else 2 * shared / (expected + actual)
