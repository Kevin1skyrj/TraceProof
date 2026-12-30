"""Retrieval metrics. R is the labelled set of relevant ids; D is the ranked result list."""

from __future__ import annotations

from typing import ClassVar

from pydantic import Field

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators.base import Category, Evaluator, Measurement, Unavailable, required


class _Rag(Evaluator):
    category: ClassVar[Category] = "rag"


def _ranked(case: EvaluationInput) -> list[str]:
    """Retrieved ids by rank. Repeats, such as chunks of one document, count once."""
    documents = required(case.observed.retrieved, "The retrieved context")
    return list(dict.fromkeys(document.id for document in documents))


def _relevant(case: EvaluationInput) -> set[str]:
    """Recall divides by |R|, so it is undefined when nothing is relevant."""
    relevant = set(required(case.expected.sources, "A list of relevant sources"))
    if not relevant:
        raise Unavailable("No source is relevant to this case, so retrieval cannot be scored")
    return relevant


def _hits(ranked: list[str], relevant: set[str]) -> list[dict[str, object]]:
    return [{"id": d, "rank": i} for i, d in enumerate(ranked, 1) if d in relevant]


class RecallAtK(_Rag):
    """|R ∩ D[:k]| / |R|"""

    name: ClassVar[str] = "recall_at_k"
    k: int = Field(default=5, ge=1)

    def measure(self, case: EvaluationInput) -> Measurement:
        relevant, ranked = _relevant(case), _ranked(case)[: self.k]
        hits = _hits(ranked, relevant)
        text = f"{len(hits)} of {len(relevant)} relevant sources in the top {self.k}"
        missed = [{"missed": d} for d in sorted(relevant - set(ranked))]
        return Measurement(len(hits) / len(relevant), text, hits + missed)


class PrecisionAtK(_Rag):
    """|R ∩ D[:k]| / k. Returning fewer than k results lowers the score."""

    name: ClassVar[str] = "precision_at_k"
    k: int = Field(default=5, ge=1)

    def measure(self, case: EvaluationInput) -> Measurement:
        hits = _hits(_ranked(case)[: self.k], _relevant(case))
        return Measurement(len(hits) / self.k, f"{len(hits)} of {self.k} slots relevant", hits)


class ContextRecall(_Rag):
    """|R ∩ D| / |R|, over everything retrieved."""

    name: ClassVar[str] = "context_recall"

    def measure(self, case: EvaluationInput) -> Measurement:
        relevant = _relevant(case)
        hits = _hits(_ranked(case), relevant)
        text = f"{len(hits)} of {len(relevant)} relevant sources retrieved"
        return Measurement(len(hits) / len(relevant), text, hits)


class ContextPrecision(_Rag):
    """Mean of precision@i over the ranks i that hold a relevant source.

    Rewards placing relevant sources first. It ignores relevant sources that were never
    retrieved, so read it together with context recall.
    """

    name: ClassVar[str] = "context_precision"

    def measure(self, case: EvaluationInput) -> Measurement:
        relevant, ranked = _relevant(case), _ranked(case)
        ranks = [i for i, d in enumerate(ranked, 1) if d in relevant]
        if not ranks:
            return Measurement(0.0, "No relevant source was retrieved")
        score = sum(n / rank for n, rank in enumerate(ranks, 1)) / len(ranks)
        return Measurement(score, f"Relevant sources at ranks {ranks}", _hits(ranked, relevant))


class ReciprocalRank(_Rag):
    """1 / rank of the first relevant source, or 0. Its dataset average is the MRR."""

    name: ClassVar[str] = "reciprocal_rank"

    def measure(self, case: EvaluationInput) -> Measurement:
        hits = _hits(_ranked(case), _relevant(case))
        if not hits:
            return Measurement(0.0, "No relevant source was retrieved")
        rank = int(str(hits[0]["rank"]))
        return Measurement(1 / rank, f"First relevant source at rank {rank}", hits[:1])


class CitationValidity(_Rag):
    """Fraction of cited ids that were actually retrieved. Detects invented citations."""

    name: ClassVar[str] = "citation_validity"

    def measure(self, case: EvaluationInput) -> Measurement:
        cited, retrieved = set(case.observed.citations), set(_ranked(case))
        if not cited:
            raise Unavailable("The answer cites nothing")
        invented = sorted(cited - retrieved)
        return Measurement(
            1 - len(invented) / len(cited),
            f"{len(invented)} of {len(cited)} citations were never retrieved",
            [{"not_retrieved": d} for d in invented],
        )


class EvidenceCoverage(_Rag):
    """Fraction of relevant sources that were both retrieved and cited."""

    name: ClassVar[str] = "evidence_coverage"

    def measure(self, case: EvaluationInput) -> Measurement:
        relevant, retrieved = _relevant(case), set(_ranked(case))
        used = relevant & retrieved & set(case.observed.citations)
        evidence = [
            {"id": d, "problem": "not cited" if d in retrieved else "not retrieved"}
            for d in sorted(relevant - used)
        ]
        text = f"{len(used)} of {len(relevant)} relevant sources retrieved and cited"
        return Measurement(len(used) / len(relevant), text, evidence)
