"""Metrics from embeddings. A usable threshold depends on the embedding model."""

from __future__ import annotations

import math
import re
from typing import ClassVar

from pydantic import Field

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators.base import Category, Evaluator, Measurement, Unavailable, required

# Every sentence is compared with every other one.
MAX_SENTENCES = 300
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def cosine(a: list[float], b: list[float]) -> float:
    """dot(a, b) / (|a| |b|), or 0 when either vector is all zeros."""
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def similarity(a: list[float], b: list[float]) -> float:
    """Cosine limited to 0..1. A negative cosine counts as unrelated."""
    return min(1.0, max(0.0, cosine(a, b)))


class _Semantic(Evaluator):
    category: ClassVar[Category] = "semantic"
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    threshold: float = Field(default=0.8, ge=0.0, le=1.0)

    def _embed(self, texts: list[str]) -> tuple[list[list[float]], float | None]:
        result = self.resources.embedding(self.provider).embed(self.model, texts)
        return result.vectors, self.resources.price(self.provider, self.model, result.usage)

    def _compare(self, a: str, b: str, what: str) -> Measurement:
        if not a.strip() or not b.strip():
            return Measurement(0.0, "One of the texts is empty")
        vectors, cost = self._embed([a, b])
        score = similarity(*vectors)
        return Measurement(score, f"Cosine similarity to {what}: {score:.3f}", cost_usd=cost)


class EmbeddingSimilarity(_Semantic):
    """cosine(output, reference)"""

    name: ClassVar[str] = "embedding_similarity"

    def measure(self, case: EvaluationInput) -> Measurement:
        reference = required(case.expected.answer, "A reference answer")
        return self._compare(case.observed.output, reference, "the reference")


class AnswerRelevance(_Semantic):
    """cosine(output, query). Shows whether the answer is on topic, not whether it is right."""

    name: ClassVar[str] = "answer_relevance"
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)

    def measure(self, case: EvaluationInput) -> Measurement:
        return self._compare(case.observed.output, case.query, "the query")


class SemanticAgreement(_Semantic):
    """Sentence-level F1.

    P is the mean, over output sentences, of the best similarity to any reference sentence.
    R is the same from the reference side. The score is 2PR / (P + R). Unlike a single
    cosine, it drops when the output leaves out or adds a sentence.
    """

    name: ClassVar[str] = "semantic_agreement"

    def measure(self, case: EvaluationInput) -> Measurement:
        ours = _sentences(case.observed.output)
        theirs = _sentences(required(case.expected.answer, "A reference answer"))
        if not ours or not theirs:
            return Measurement(0.0, "One of the texts is empty")
        vectors, cost = self._embed(ours + theirs)
        a, b = vectors[: len(ours)], vectors[len(ours) :]
        table = [[similarity(x, y) for y in b] for x in a]
        best_ours = [max(row) for row in table]
        best_theirs = [max(column) for column in zip(*table, strict=True)]
        precision = sum(best_ours) / len(best_ours)
        recall = sum(best_theirs) / len(best_theirs)
        both = precision + recall
        score = 2 * precision * recall / both if both else 0.0
        weakest = min(range(len(theirs)), key=best_theirs.__getitem__)
        return Measurement(
            min(1.0, score),
            f"Sentence precision {precision:.3f}, recall {recall:.3f}",
            [{"least_covered": theirs[weakest], "similarity": round(best_theirs[weakest], 3)}],
            cost,
        )


class RetrievalRelevance(_Semantic):
    """Mean cosine between the query and each retrieved text. Needs no labels."""

    name: ClassVar[str] = "retrieval_relevance"
    category: ClassVar[Category] = "rag"
    threshold: float = Field(default=0.3, ge=0.0, le=1.0)

    def measure(self, case: EvaluationInput) -> Measurement:
        documents = required(case.observed.retrieved, "The retrieved context")
        texts = [(d.id, d.text) for d in documents if d.text.strip()]
        if not texts:
            raise Unavailable("No retrieved text was recorded")
        vectors, cost = self._embed([case.query, *(text for _, text in texts)])
        scores = [similarity(vectors[0], v) for v in vectors[1:]]
        evidence = [
            {"id": i, "similarity": round(s, 3)} for (i, _), s in zip(texts, scores, strict=True)
        ]
        mean = sum(scores) / len(scores)
        return Measurement(min(1.0, mean), f"Mean over {len(scores)} documents", evidence, cost)


def _sentences(text: str) -> list[str]:
    found = [s.strip() for s in _SENTENCE.split(text) if s.strip()]
    if len(found) > MAX_SENTENCES:
        raise ValueError(f"A text has {len(found)} sentences; {MAX_SENTENCES} are the limit")
    return found
