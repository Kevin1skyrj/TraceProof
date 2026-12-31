"""LLM-as-a-judge evaluators.

The judge model is treated as an unreliable reader. Its reply is validated, claim-based
scores are recomputed from the claims, quotes are checked against the source, and the
threshold, not the model, decides whether a case passed.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators import rubrics
from traceproof_evaluators.base import Category, Evaluator, Measurement, Unavailable, required
from traceproof_evaluators.deterministic import normalize
from traceproof_providers.types import Completion, CompletionRequest, Message


class JudgeReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    passed: bool
    reason: str = Field(min_length=1)
    supported_claims: list[str]
    unsupported_claims: list[str]
    evidence: list[str]


# Written out by hand: providers accept only a subset of JSON Schema, without number ranges.
REPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "supported_claims": {"type": "array", "items": {"type": "string"}},
        "unsupported_claims": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "score": {"type": "number"},
        "passed": {"type": "boolean"},
    },
    "required": [
        "reason",
        "supported_claims",
        "unsupported_claims",
        "evidence",
        "score",
        "passed",
    ],
    "additionalProperties": False,
}


class JudgeFailed(Exception):
    """No usable reply. Carries the cost, because failed attempts are billed too."""

    def __init__(self, message: str, cost_usd: float | None) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd


class _Judge(Evaluator):
    category: ClassVar[Category] = "judge"
    rubric: ClassVar[rubrics.Rubric]

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=16_000, ge=256, le=128_000)
    # Resends after an unusable reply. The provider adapter handles network retries.
    max_attempts: int = Field(default=2, ge=1, le=5)

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        """Everything the judge may read. Overridden where a rubric needs more."""
        return {"query": case.query, "output": case.observed.output}

    def measure(self, case: EvaluationInput) -> Measurement:
        material = self.material(case)  # raises Unavailable before any money is spent
        request = CompletionRequest(
            model=self.model,
            system=self.rubric.system_prompt,
            # JSON encoding means no value can close its own field and pose as the prompt.
            messages=[Message(role="user", content=json.dumps(material, ensure_ascii=False))],
            temperature=self.temperature,
            max_output_tokens=self.max_output_tokens,
            json_schema=REPLY_SCHEMA,
        )
        reply, cost = self._ask(request)
        return self._score(reply, material, cost)

    def _ask(self, request: CompletionRequest) -> tuple[JudgeReply, float | None]:
        chat = self.resources.chat(self.provider)
        costs: list[float | None] = []
        problem = ""
        for _ in range(self.max_attempts):
            try:
                completion = chat.complete(request)
            except Exception as exc:
                if costs:
                    exc.cost_usd = _sum(costs)  # type: ignore[attr-defined]
                raise
            costs.append(self.resources.price(self.provider, self.model, completion.usage))
            try:
                return _parse(completion), _sum(costs)
            except ValueError as exc:
                problem = str(exc)
        raise JudgeFailed(
            f"No usable reply in {self.max_attempts} attempts: {problem}", _sum(costs)
        )

    def _score(
        self, reply: JudgeReply, material: dict[str, Any], cost: float | None
    ) -> Measurement:
        score = reply.score
        if self.rubric.claims:
            count = len(reply.supported_claims) + len(reply.unsupported_claims)
            if count == 0:
                raise Unavailable("The output makes no factual claim to check")
            # Recomputed, because models often report a score that contradicts their lists.
            score = len(reply.supported_claims) / count
        source = normalize(" ".join(_strings(material)))
        evidence: list[dict[str, Any]] = [
            {"quote": q, "verified": normalize(q) in source} for q in reply.evidence
        ]
        evidence += [{"unsupported_claim": c} for c in reply.unsupported_claims]
        evidence += [{"supported_claim": c} for c in reply.supported_claims]
        evidence.append({"judge": f"{self.provider}/{self.model}", "rubric": self.rubric.version})
        return Measurement(score, reply.reason, evidence, cost)


def _parse(completion: Completion) -> JudgeReply:
    if completion.finish != "stop":
        raise ValueError(f"the judge stopped with {completion.finish!r}")
    try:
        return JudgeReply.model_validate_json(completion.text)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        raise ValueError(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from None


def _sum(costs: list[float | None]) -> float | None:
    known = [c for c in costs if c is not None]
    return sum(known) if len(known) == len(costs) and known else None


def _strings(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return [str(value)] if value is not None else []


def _context(case: EvaluationInput) -> list[dict[str, str]]:
    documents = required(case.observed.retrieved, "The retrieved context")
    texts = [{"id": d.id, "text": d.text} for d in documents if d.text.strip()]
    if documents and not texts:
        raise Unavailable("Only document ids were recorded, not their text")
    return texts


def _tools(case: EvaluationInput) -> list[dict[str, Any]]:
    return [call.model_dump(mode="json") for call in case.observed.tool_calls]


class AnswerCorrectness(_Judge):
    """Whether the output agrees with the reference answer."""

    name: ClassVar[str] = "answer_correctness"
    rubric: ClassVar[rubrics.Rubric] = rubrics.CORRECTNESS

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        reference = required(case.expected.answer, "A reference answer")
        return super().material(case) | {"reference_answer": reference}


class Groundedness(_Judge):
    """supported claims / all claims, against the retrieved context only."""

    name: ClassVar[str] = "groundedness"
    rubric: ClassVar[rubrics.Rubric] = rubrics.GROUNDEDNESS

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        return super().material(case) | {"retrieved_context": _context(case)}


class Faithfulness(_Judge):
    """Whether the output distorts its sources. Silence in a source is not penalised."""

    name: ClassVar[str] = "faithfulness"
    rubric: ClassVar[rubrics.Rubric] = rubrics.FAITHFULNESS

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        sources = {"retrieved_context": _context(case), "tool_calls": _tools(case)}
        return super().material(case) | sources


class UnsupportedClaims(_Judge):
    """Passes only when every claim is supported by some part of the material."""

    name: ClassVar[str] = "unsupported_claims"
    rubric: ClassVar[rubrics.Rubric] = rubrics.UNSUPPORTED
    threshold: float = Field(default=1.0, ge=0.0, le=1.0)

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        sources = {
            "retrieved_context": _context(case) if case.observed.retrieved is not None else None,
            "tool_calls": _tools(case) or None,
            "reference_answer": case.expected.answer,
        }
        given = {key: value for key, value in sources.items() if value is not None}
        if not given:
            raise Unavailable("There is no context, tool result or reference to check against")
        return super().material(case) | given


class Relevance(_Judge):
    """Whether the output addresses the question that was asked."""

    name: ClassVar[str] = "relevance"
    rubric: ClassVar[rubrics.Rubric] = rubrics.RELEVANCE


class Completeness(_Judge):
    """Whether every part of the question is answered."""

    name: ClassVar[str] = "completeness"
    rubric: ClassVar[rubrics.Rubric] = rubrics.COMPLETENESS

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        reference = case.expected.answer
        extra = {} if reference is None else {"reference_answer": reference}
        return super().material(case) | extra


class InstructionFollowing(_Judge):
    """Whether the output obeys the instructions in the query."""

    name: ClassVar[str] = "instruction_following"
    rubric: ClassVar[rubrics.Rubric] = rubrics.INSTRUCTIONS


class CitationSupport(_Judge):
    """supported claims / all claims, among claims that cite a source."""

    name: ClassVar[str] = "citation_support"
    rubric: ClassVar[rubrics.Rubric] = rubrics.CITATIONS

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        if not case.observed.citations:
            raise Unavailable("The answer cites nothing")
        sources = {"citations": case.observed.citations, "retrieved_context": _context(case)}
        return super().material(case) | sources


class TaskCompletion(_Judge):
    """Whether the task was finished, judging by the output and tool results."""

    name: ClassVar[str] = "task_completion"
    rubric: ClassVar[rubrics.Rubric] = rubrics.TASK

    def material(self, case: EvaluationInput) -> dict[str, Any]:
        return super().material(case) | {"tool_calls": _tools(case)}
