from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from traceproof_core.datasets import (
    DatasetError,
    Example,
    content_hash,
    near_duplicates,
    parse_jsonl,
)

LEGACY = Path(__file__).parents[2] / "legacy" / "examples" / "cases.jsonl"


def example(example_id: str, query: str = "q", **extra: Any) -> Example:
    return Example(id=example_id, query=query, provenance="synthetic", **extra)


def line(**row: Any) -> str:
    return json.dumps({"id": "a", "query": "q", "provenance": "synthetic"} | row)


def test_original_dataset_still_loads() -> None:
    examples = {e.id: e for e in parse_jsonl(LEGACY.read_text(encoding="utf-8"))}
    assert len(examples) == 12
    refusal = examples["F04"].expected
    assert (refusal.should_refuse, refusal.answer, refusal.tool_calls) == (True, None, [])
    assert examples["F05"].expected.sources == ["week11/total", "week12/total"]
    assert {e.provenance for e in examples.values()} == {"synthetic"}


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "empty"),
        ("\n\n", "empty"),
        (line() + "\n{oops", "Line 2: invalid JSON"),
        (line() + "\n\n" + line(), "Line 3: id 'a' repeats line 1"),
        (line(split="test"), "Line 1: split"),
        (line(expectd={}), "Line 1: expectd"),
        (json.dumps({"id": "a", "query": "q"}), "Line 1: provenance"),
        ("[1]", "Line 1"),
        ("[" * 100_000, "Line 1"),
    ],
)
def test_bad_files_name_the_line(text, problem) -> None:
    with pytest.raises(DatasetError, match=problem):
        parse_jsonl(text)


def test_unicode_line_separators_inside_strings_are_kept() -> None:
    raw = '\ufeff{"id": "a", "query": "x\u2028y", "provenance": "human"}\r\n'
    assert parse_jsonl(raw)[0].query == "x\u2028y"


def test_hash_depends_on_content_and_not_on_order() -> None:
    a, b = example("a"), example("b")
    assert content_hash([a, b]) == content_hash([b, a])
    assert content_hash([a]) != content_hash([example("a", "other")])


def test_near_duplicates() -> None:
    text = "How many card complaints arrived in week twelve of this year"
    examples = [
        example("a", text),
        example("b", text.upper() + "?", split="held_out"),
        example("c", "Who owns the design folder", split="held_out"),
        example("d", text + " exactly"),
    ]
    # a and d have 9 and 10 trigrams, 9 of them shared: 9 / 10.
    assert near_duplicates(examples) == [("a", "b", 1.0), ("a", "d", 0.9), ("b", "d", 0.9)]
    leaks = near_duplicates(examples, across_splits_only=True)
    assert [(x, y) for x, y, _ in leaks] == [("a", "b"), ("b", "d")]
