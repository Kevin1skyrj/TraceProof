"""Quality gates, configured in YAML.

Gates fail closed: a threshold on something that was not measured fails, because a silent
pass would hide exactly the breakage that gates exist to catch.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from traceproof_core.runs import Change, Comparison, RunSummary

ALIASES = {
    "correctness": "answer_correctness",
    "retrieval_recall": "recall_at_k",
    "tool_selection_accuracy": "tool_selection",
}
LIMITS = {
    "min_pass_rate",
    "max_unsupported_claim_rate",
    "max_cost_usd",
    "max_latency_ms",
    "max_regressions",
    "max_evaluator_errors",
}


class ConfigError(ValueError):
    pass


class EvaluatorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    config: dict[str, Any] = Field(default_factory=dict)


class Price(BaseModel):
    """USD per million tokens, supplied by the user. No prices are built in."""

    model_config = ConfigDict(extra="forbid")

    input: Decimal = Field(ge=0)
    output: Decimal | None = Field(default=None, ge=0)


class EvaluationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str
    evaluators: list[EvaluatorConfig] = Field(default_factory=list)
    thresholds: dict[str, float] = Field(default_factory=dict)
    # Keyed by "provider/model".
    prices: dict[str, Price] = Field(default_factory=dict)

    @field_validator("evaluators", mode="before")
    @classmethod
    def _names_only(cls, value: Any) -> Any:
        """``- exact_match`` is short for ``- name: exact_match``."""
        if not isinstance(value, list):
            return value
        return [{"name": v} if isinstance(v, str) else v for v in value]

    @field_validator("evaluators")
    @classmethod
    def _unique(cls, value: list[EvaluatorConfig]) -> list[EvaluatorConfig]:
        if len({e.name for e in value}) != len(value):
            raise ValueError("each evaluator can be listed once")
        return value

    @field_validator("thresholds", mode="before")
    @classmethod
    def _numbers(cls, value: Any) -> Any:
        for name, limit in value.items() if isinstance(value, dict) else ():
            if isinstance(limit, bool) or not isinstance(limit, int | float) or not limit >= 0:
                raise ValueError(f"{name} must be a non-negative number")
            if name not in LIMITS - {"min_pass_rate", "max_unsupported_claim_rate"} and limit > 1:
                raise ValueError(f"{name} is a score, so it must be between 0 and 1")
        return value


class GateResult(BaseModel):
    name: str
    limit: float
    actual: float | None
    passed: bool
    detail: str


def load_config(text: str) -> EvaluationConfig:
    try:
        data = yaml.safe_load(text)
        if not isinstance(data, dict) or set(data) != {"evaluation"}:
            raise ConfigError("Expected a single top-level key, `evaluation`")
        return EvaluationConfig.model_validate(data["evaluation"])
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML: {exc}") from None
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        raise ConfigError(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from None


def _gate(name: str, limit: float, actual: float | None, *, minimum: bool, what: str) -> GateResult:
    if actual is None:
        return GateResult(
            name=name, limit=limit, actual=None, passed=False, detail=f"{what} was not measured"
        )
    # The tolerance absorbs floating-point error in means.
    passed = actual >= limit - 1e-9 if minimum else actual <= limit + 1e-9
    word = "at least" if minimum else "at most"
    detail = f"{what} is {actual:.6g}; {word} {limit:g} required"
    return GateResult(name=name, limit=limit, actual=actual, passed=passed, detail=detail)


def check_gates(
    thresholds: dict[str, float], summary: RunSummary, comparison: Comparison | None = None
) -> list[GateResult]:
    results = []
    for name, limit in thresholds.items():
        actual: float | None
        if name == "min_pass_rate":
            actual, minimum, what = summary.pass_rate, True, "The case pass rate"
        elif name == "max_cost_usd":
            actual, minimum, what = summary.mean_cost_usd, False, "The mean cost per request"
        elif name == "max_latency_ms":
            actual, minimum, what = summary.latency_p95_ms, False, "P95 latency"
        elif name == "max_regressions":
            actual = None if comparison is None else comparison.count(Change.REGRESSION)
            minimum, what = False, "The number of regressions"
        elif name == "max_evaluator_errors":
            actual = sum(e.errors for e in summary.evaluators.values())
            minimum, what = False, "The number of evaluator errors"
        elif name == "max_unsupported_claim_rate":
            claims = summary.evaluators.get("unsupported_claims")
            rate = claims.pass_rate if claims else None
            actual = None if rate is None else 1 - rate
            minimum, what = False, "The share of answers with unsupported claims"
        else:
            evaluator = summary.evaluators.get(ALIASES.get(name, name))
            actual = evaluator.mean_score if evaluator else None
            minimum, what = True, f"The mean {name} score"
        results.append(_gate(name, limit, actual, minimum=minimum, what=what))
    return results
