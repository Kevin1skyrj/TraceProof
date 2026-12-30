"""Evaluation datasets: parsing, identity and split hygiene."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from traceproof_core.evaluation import Expectation, ToolCall

MAX_EXAMPLES = 10_000
_WORD = re.compile(r"\w+")


class DatasetError(ValueError):
    """The file cannot be used as a dataset. The message names the line."""


class Example(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=200)
    query: str = Field(min_length=1)
    # Anything else the application needs, such as earlier turns or documents.
    context: dict[str, Any] = Field(default_factory=dict)
    expected: Expectation = Field(default_factory=Expectation)
    category: str = Field(default="uncategorized", min_length=1, max_length=100)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    split: Literal["dev", "held_out"] = "dev"
    provenance: Literal["synthetic", "public", "human", "production"]
    # Names of the evaluators that matter for this case. Empty means all of them.
    criteria: list[str] = Field(default_factory=list)


def _from_legacy(row: dict[str, Any]) -> dict[str, Any]:
    """Cases of the original replay tool, where ABSTAIN means a required refusal."""
    refuse = row["answer"] == "ABSTAIN"
    calls = [] if row["tool"] == "none" else [ToolCall(name=row["tool"])]
    expected = Expectation(
        answer=None if refuse else row["answer"],
        sources=row["sources"],
        tool_calls=calls,
        should_refuse=refuse,
    )
    return {
        "id": row["id"],
        "query": row["question"],
        "expected": expected.model_dump(),
        "provenance": "synthetic",
    }


def parse_jsonl(text: str) -> list[Example]:
    """One example per line. Accepts the original tool's format too."""
    examples: list[Example] = []
    seen: dict[str, int] = {}
    # Not splitlines(), which also splits on characters that are legal inside JSON strings.
    for number, line in enumerate(text.removeprefix("\ufeff").split("\n"), 1):
        if not line.strip():
            continue
        if len(examples) >= MAX_EXAMPLES:
            raise DatasetError(f"More than {MAX_EXAMPLES} examples")
        try:
            row = json.loads(line)
            if isinstance(row, dict) and row.keys() == {
                "id",
                "question",
                "answer",
                "tool",
                "sources",
            }:
                row = _from_legacy(row)
            example = Example.model_validate(row)
        except ValidationError as exc:
            first = exc.errors(include_input=False, include_url=False)[0]
            where = ".".join(map(str, first["loc"])) or "example"
            raise DatasetError(f"Line {number}: {where}: {first['msg']}") from None
        except (ValueError, RecursionError) as exc:
            raise DatasetError(f"Line {number}: invalid JSON: {exc}") from None
        if example.id in seen:
            raise DatasetError(f"Line {number}: id {example.id!r} repeats line {seen[example.id]}")
        seen[example.id] = number
        examples.append(example)
    if not examples:
        raise DatasetError("The dataset is empty")
    return examples


def digest(value: Any) -> str:
    """SHA-256 of canonical JSON, so equal content always has an equal hash."""
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8", "surrogatepass")).hexdigest()


def content_hash(examples: Iterable[Example]) -> str:
    """Identifies the content whatever the order of the lines."""
    return digest([e.model_dump(mode="json") for e in sorted(examples, key=lambda e: e.id)])


def _shingles(text: str) -> frozenset[tuple[str, ...]]:
    words = _WORD.findall(text.casefold())
    return frozenset(tuple(words[i : i + 3]) for i in range(max(1, len(words) - 2)))


def near_duplicates(
    examples: Sequence[Example], threshold: float = 0.8, across_splits_only: bool = False
) -> list[tuple[str, str, float]]:
    """Pairs whose queries have a Jaccard similarity of word trigrams >= threshold.

    An inverted index means only pairs that share a trigram are compared.
    """
    sets = [_shingles(e.query) for e in examples]
    index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    found = []
    for i, current in enumerate(sets):
        shared = Counter(j for shingle in current for j in index[shingle])
        for j, overlap in shared.items():
            score = overlap / (len(current) + len(sets[j]) - overlap)
            other_split = examples[i].split != examples[j].split
            if score >= threshold and (other_split or not across_splits_only):
                found.append((examples[j].id, examples[i].id, round(score, 3)))
        for shingle in current:
            index[shingle].append(i)
    return sorted(found)
