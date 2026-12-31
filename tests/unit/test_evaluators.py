"""Every expected score here was worked out by hand from the documented definition."""

from __future__ import annotations

import json
import socket
import subprocess
import time
from typing import Any

import pytest
from pydantic import ValidationError

from traceproof_core.evaluation import (
    EvaluationInput,
    EvaluationResult,
    Expectation,
    Observation,
    Outcome,
    RetrievedDocument,
    ToolCall,
)
from traceproof_evaluators import schema_check
from traceproof_evaluators.registry import available, create


def call(name: str, error: str | None = None, **arguments: Any) -> ToolCall:
    return ToolCall(name=name, arguments=arguments, error=error)


def run(
    evaluator: str,
    output: str = "",
    *,
    config: dict[str, Any] | None = None,
    retrieved: list[str] | None = None,
    citations: tuple[str, ...] = (),
    calls: tuple[ToolCall, ...] = (),
    refused: bool | None = None,
    **expected: Any,
) -> EvaluationResult:
    documents = None if retrieved is None else [RetrievedDocument(id=i) for i in retrieved]
    observed = Observation(
        output=output,
        retrieved=documents,
        citations=list(citations),
        tool_calls=list(calls),
        refused=refused,
    )
    case = EvaluationInput(query="q", expected=Expectation(**expected), observed=observed)
    return create(evaluator, config).evaluate(case)


@pytest.mark.parametrize(
    ("evaluator", "output", "answer", "score"),
    [
        ("exact_match", "18", "18", 1),
        ("exact_match", "18 ", "18", 0),
        ("normalized_match", "  cArDS\n and  Loans ", "cards and loans", 1),
        ("normalized_match", "\uff11\uff18", "18", 1),
        ("normalized_match", "card", "cards", 0),
        ("contains", "The answer is Cards.", "cards", 1),
        ("numeric_tolerance", "about 1,234.5 USD", "1234.5", 1),
        ("numeric_tolerance", "-6", "6", 0),
        ("numeric_tolerance", "\u22126", "-6", 1),
        ("numeric_tolerance", "between 10-12", "10", 0),
        ("numeric_tolerance", "none", "3", 0),
    ],
)
def test_text_and_number_matching(evaluator, output, answer, score) -> None:
    assert run(evaluator, output, answer=answer).score == score


def test_several_numbers_are_ambiguous_unless_a_position_is_chosen() -> None:
    text = "In week 12 there were 18"
    assert "Ambiguous" in run("numeric_tolerance", text, answer="18").explanation
    assert run("numeric_tolerance", text, answer="18", config={"position": "last"}).score == 1
    assert run("numeric_tolerance", text, answer="18", config={"position": "first"}).score == 0


def test_numeric_tolerances() -> None:
    assert run("numeric_tolerance", "10.4", answer="10", config={"absolute": 0.5}).score == 1
    assert run("numeric_tolerance", "10.6", answer="10", config={"absolute": 0.5}).score == 0
    assert run("numeric_tolerance", "102", answer="100", config={"relative": 0.02}).score == 1


def test_contains_scores_the_fraction_found() -> None:
    result = run("contains", "alpha beta", config={"substrings": ["Alpha", "gamma"]})
    assert (result.score, result.evidence) == (0.5, [{"missing": "gamma"}])


def test_regex() -> None:
    assert run("regex_match", "id C-114.", config={"pattern": r"C-\d+"}).score == 1
    assert run("regex_match", "id C-114", config={"pattern": r"C-\d+", "full": True}).score == 0
    with pytest.raises(ValidationError, match="invalid pattern"):
        create("regex_match", {"pattern": "("})


def within(seconds: float, *arguments: Any, **options: Any) -> EvaluationResult:
    started = time.perf_counter()
    result = run(*arguments, **options)
    assert time.perf_counter() - started < seconds
    return result


@pytest.mark.parametrize("pattern", [r"^(a|aa|a?b?)+$", "(?:" * 40 + "a" + ")+" * 40 + "$"])
def test_no_pattern_can_block_the_process(pattern) -> None:
    result = within(2, "regex_match", "a" * 50_000 + "!", config={"pattern": pattern})
    assert result.outcome is Outcome.FAILED


def test_unsupported_patterns_are_refused_when_configured() -> None:
    with pytest.raises(ValidationError, match="invalid pattern"):
        create("regex_match", {"pattern": "a(?=b)"})


def test_hostile_schemas_are_stopped_and_the_next_check_works(monkeypatch) -> None:
    monkeypatch.setattr(schema_check, "LIMIT_SECONDS", 0.5)
    monkeypatch.setattr(schema_check.check, "__defaults__", (0.5,))
    levels = {
        f"l{i}": {"allOf": [{"$ref": f"#/$defs/l{i + 1}"}, {"$ref": f"#/$defs/l{i + 1}"}]}
        for i in range(40)
    }
    for schema, output in (
        ({"pattern": "^(a+)+$"}, json.dumps("a" * 60 + "!")),
        ({"$ref": "#/$defs/l0", "$defs": levels | {"l40": {"type": "integer"}}}, "1"),
    ):
        result = within(10, "json_schema", output, json_schema=schema)
        assert (result.outcome, result.error) == (Outcome.ERROR, "SchemaTimeout")
        assert run("json_schema", "1", json_schema={"type": "integer"}).score == 1


def test_provider_keys_do_not_reach_the_schema_process(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    started = []
    popen = subprocess.Popen
    monkeypatch.setattr(
        schema_check.subprocess, "Popen", lambda *a, **k: started.append(k["env"]) or popen(*a, **k)
    )
    monkeypatch.setattr(schema_check, "_idle", [])
    assert run("json_schema", "1", json_schema={"type": "integer"}).score == 1
    assert "ANTHROPIC_API_KEY" not in started[0]


def test_long_inputs_cannot_cause_quadratic_work() -> None:
    fenced = "```json" + "\n" * 200_000
    assert within(1, "json_valid", fenced, config={"allow_code_fence": True}).score == 0
    with pytest.raises(ValidationError):
        Observation(output="", tool_calls=[call("a")] * 1_001)
    with pytest.raises(ValidationError):
        Expectation(tool_calls=[call("a")] * 1_001)


@pytest.mark.parametrize(
    ("output", "score"), [('{"a": 1}', 1), ("[NaN]", 0), ("{a: 1}", 0), ("[" * 100_000, 0)]
)
def test_json_validity(output, score) -> None:
    assert run("json_valid", output).score == score


def test_code_fences_are_accepted_only_on_request() -> None:
    fenced = '```json\n{"a": 1}\n```'
    assert run("json_valid", fenced).score == 0
    assert run("json_valid", fenced, config={"allow_code_fence": True}).score == 1


def test_json_schema() -> None:
    schema = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
        "required": ["n", "s"],
    }
    assert run("json_schema", '{"n": 1, "s": ""}', json_schema=schema).score == 1
    bad = run("json_schema", '{"n": "x"}', json_schema=schema)
    assert (bad.score, len(bad.evidence)) == (0, 2)
    assert run("json_schema", "{}", json_schema={"type": 5}).outcome is Outcome.ERROR


def test_json_schema_never_fetches_remote_references() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.2)
        schema = {"$ref": f"http://127.0.0.1:{server.getsockname()[1]}/schema.json"}
        assert run("json_schema", "{}", json_schema=schema).outcome is Outcome.ERROR
        with pytest.raises(TimeoutError):
            server.accept()


def test_required_fields() -> None:
    config = {"fields": ["a.b", "c", "d"]}
    result = run("required_fields", '{"a": {"b": 0}, "c": null}', config=config)
    assert result.score == pytest.approx(1 / 3)
    assert run("required_fields", "[]", config=config).score == 0


def test_citations() -> None:
    def score(cited: tuple[str, ...], sources: list[str]) -> float | None:
        return run("citation_ids", citations=cited, sources=sources).score

    assert score(("b", "a", "a"), ["a", "b"]) == 1
    assert score(("a", "x"), ["a", "b"]) == 0.5  # 2*1 / (2+2)
    assert score((), []) == 1
    assert score(("x",), []) == 0


def test_refusal() -> None:
    assert run("refusal", refused=True, should_refuse=True).score == 1
    assert run("refusal", refused=False, should_refuse=True).score == 0
    assert run("refusal", refused=True, should_refuse=False).score == 0


def test_tool_selection_and_arguments() -> None:
    expected = [call("search", q="fees"), call("count", week=12)]
    swapped = (call("count", week=12), call("search", q="fees"))
    assert run("tool_selection", calls=swapped, tool_calls=expected).score == 1
    assert run("tool_arguments", calls=swapped, tool_calls=expected).score == 1
    wrong = (call("search", q="fees"), call("search", q="fees"), call("count", week=11))
    # 2 shared of 2 expected and 3 made: 2*2 / (2+3)
    assert run("tool_selection", calls=wrong, tool_calls=expected).score == 0.8
    result = run("tool_arguments", calls=wrong, tool_calls=expected)
    assert result.score == 0.5
    assert result.evidence[0]["observed"] == [{"week": 11}]
    assert run("tool_selection", calls=(), tool_calls=[]).score == 1


@pytest.mark.parametrize(
    ("evaluator", "config", "score"),
    [
        # Retrieved x a y b z; relevant a b c. Hits at ranks 2 and 4.
        ("recall_at_k", {"k": 2}, 1 / 3),
        ("recall_at_k", {"k": 5}, 2 / 3),
        ("precision_at_k", {"k": 2}, 1 / 2),
        ("precision_at_k", {"k": 10}, 2 / 10),
        ("context_recall", None, 2 / 3),
        ("context_precision", None, (1 / 2 + 2 / 4) / 2),
        ("reciprocal_rank", None, 1 / 2),
        ("evidence_coverage", None, 1 / 3),
        ("citation_validity", None, 1 / 2),
    ],
)
def test_retrieval_metrics(evaluator, config, score) -> None:
    result = run(
        evaluator,
        config=config,
        retrieved=["x", "a", "x", "y", "b", "z"],
        citations=("a", "invented"),
        sources=["a", "b", "c"],
    )
    assert result.score == pytest.approx(score)


@pytest.mark.parametrize(
    "evaluator",
    ["recall_at_k", "precision_at_k", "context_recall", "context_precision", "reciprocal_rank"],
)
def test_retrieving_nothing_scores_zero_but_unrecorded_retrieval_is_unavailable(evaluator) -> None:
    assert run(evaluator, retrieved=[], sources=["a"]).score == 0
    assert run(evaluator, retrieved=None, sources=["a"]).outcome is Outcome.UNAVAILABLE
    assert run(evaluator, retrieved=["a"], sources=[]).outcome is Outcome.UNAVAILABLE


def test_agent_metrics() -> None:
    expected = [call("a"), call("b"), call("c")]
    # a c b: the longest common subsequence has length 2 of 3.
    calls = (call("a"), call("c"), call("b"))
    assert run("tool_sequence", calls=calls, tool_calls=expected).score == pytest.approx(2 / 3)
    # a, a (failed), b (failed), a: one extra "a" beyond... three "a" calls, one expected.
    calls = (call("a"), call("a", error="timeout"), call("b", error="timeout"), call("a"))
    assert run("unnecessary_tool_calls", calls=calls, tool_calls=expected).score == 0.5
    assert run("tool_execution_success", calls=calls).score == 0.5
    recovery = run("error_recovery", calls=calls)
    assert (recovery.score, recovery.evidence) == (0.5, [{"unrecovered": "b"}])
    assert run("step_count", calls=calls, config={"max_steps": 2}).score == 0.5
    assert run("step_count", calls=calls, config={"max_steps": 4}).score == 1


def test_missing_ground_truth_is_unavailable_and_never_a_failure() -> None:
    configs = {
        "regex_match": {"pattern": "x"},
        "required_fields": {"fields": ["x"]},
        "step_count": {"max_steps": 1},
    }
    # These need no labels: they check the output, or the run, against configuration.
    label_free = {"json_valid", *configs}
    for name, kind in available().items():
        if "provider" in kind.model_fields:
            continue  # covered in test_model_based_evaluators.py
        result = run(name, "text", config=configs.get(name))
        if name not in label_free:
            assert result.outcome is Outcome.UNAVAILABLE, name
            assert result.score is None
            assert result.explanation


def test_thresholds_decide_the_outcome() -> None:
    config = {"substrings": ["a", "z"], "threshold": 0.5}
    result = run("contains", "a", config=config)
    assert (result.outcome, result.threshold) == (Outcome.PASSED, 0.5)
    with pytest.raises(ValidationError):
        create("exact_match", {"threshold": 1.5})
    with pytest.raises(ValidationError):
        create("exact_match", {"treshold": 0.5})  # a typo must not be ignored


def test_configuration_round_trips() -> None:
    original = create("recall_at_k", {"k": 3, "threshold": 0.8})
    assert create("recall_at_k", original.model_dump(mode="json")) == original
    with pytest.raises(ValueError, match="Unknown evaluator"):
        create("nope")
