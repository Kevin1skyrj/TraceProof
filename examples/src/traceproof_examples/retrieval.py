"""Chunking and three ways to search: BM25 keywords, vectors, and both combined."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from traceproof_core.evaluation import RetrievedDocument
from traceproof_providers import EmbeddingProvider, HashingEmbedder
from traceproof_providers.offline import words

Method = Literal["keyword", "vector", "hybrid"]
# Usual BM25 parameters, and the usual constant of reciprocal rank fusion.
_K1, _B, _RRF = 1.5, 0.75, 60


@dataclass(frozen=True)
class Chunk:
    document_id: str
    text: str


def split(text: str, size: int, overlap: int) -> list[str]:
    """Windows of ``size`` words that share ``overlap`` words with the previous one."""
    if size < 1 or not 0 <= overlap < size:
        raise ValueError("size must be positive and larger than overlap")
    tokens = text.split()
    starts = range(0, max(len(tokens) - overlap, 1), size - overlap)
    return [" ".join(tokens[i : i + size]) for i in starts]


class Index:
    """A search index in memory. Built once, then read only."""

    def __init__(
        self,
        documents: Mapping[str, str],
        *,
        chunk_size: int = 60,
        overlap: int = 15,
        embedder: EmbeddingProvider | None = None,
        embedding_model: str = "hashing-512",
        cache_queries: bool = True,
    ) -> None:
        self.chunks = [
            Chunk(key, part)
            for key, text in documents.items()
            for part in split(text, chunk_size, overlap)
        ]
        if not self.chunks:
            raise ValueError("There is nothing to index")
        self._embedder = embedder or HashingEmbedder()
        self._model = embedding_model
        self._vectors = self._embedder.embed(self._model, [c.text for c in self.chunks]).vectors
        self._queries: dict[str, list[float]] | None = {} if cache_queries else None
        counts = [Counter(words(c.text)) for c in self.chunks]
        self._lengths = [sum(c.values()) for c in counts]
        self._mean_length = max(sum(self._lengths) / len(counts), 1.0)
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for position, count in enumerate(counts):
            for word, times in count.items():
                self._postings[word].append((position, times))

    def search(self, query: str, method: Method, top_k: int) -> list[RetrievedDocument]:
        """The best documents, each represented by its best chunk."""
        if method == "keyword":
            scores = self._keyword(query)
        elif method == "vector":
            scores = self._vector(query)
        else:
            scores = fuse([self._keyword(query), self._vector(query)])
        found: dict[str, RetrievedDocument] = {}
        # The position breaks ties, so that results are the same on every run.
        for position, score in sorted(scores.items(), key=lambda item: (-item[1], item[0])):
            chunk = self.chunks[position]
            if chunk.document_id not in found:
                found[chunk.document_id] = RetrievedDocument(
                    id=chunk.document_id, text=chunk.text, score=round(score, 6)
                )
                if len(found) == top_k:
                    break
        return list(found.values())

    def _keyword(self, query: str) -> dict[int, float]:
        scores: dict[int, float] = defaultdict(float)
        for word in set(words(query)):
            postings = self._postings.get(word, [])
            rarity = math.log(1 + (len(self.chunks) - len(postings) + 0.5) / (len(postings) + 0.5))
            for position, times in postings:
                length = 1 - _B + _B * self._lengths[position] / self._mean_length
                scores[position] += rarity * times * (_K1 + 1) / (times + _K1 * length)
        return scores

    def _vector(self, query: str) -> dict[int, float]:
        wanted = None if self._queries is None else self._queries.get(query)
        if wanted is None:
            wanted = self._embedder.embed(self._model, [query]).vectors[0]
            if self._queries is not None:
                self._queries[query] = wanted
        return {i: _cosine(wanted, vector) for i, vector in enumerate(self._vectors)}


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    size = math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))
    return math.sumprod(a, b) / size if size else 0.0


def fuse(rankings: Iterable[Mapping[int, float]]) -> dict[int, float]:
    """Reciprocal rank fusion. It needs only ranks, as the scores have different scales."""
    total: dict[int, float] = defaultdict(float)
    for scores in rankings:
        ordered = sorted(scores, key=lambda i: (-scores[i], i))
        for rank, position in enumerate(ordered, 1):
            total[position] += 1 / (_RRF + rank)
    return total
