"""The demo applications, their data and the benchmark, without a server."""

from __future__ import annotations

import json
import random
import runpy
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from traceproof_core.datasets import near_duplicates
from traceproof_core.evaluation import EvaluationInput, Expectation, Observation, RetrievedDocument
from traceproof_evaluators.base import Resources
from traceproof_evaluators.offline_judge import offline_judge
from traceproof_evaluators.registry import create
from traceproof_examples import agent, complaints, runtime, support
from traceproof_examples.benchmark import target
from traceproof_examples.retrieval import Index, fuse, split
from traceproof_examples.seed import Recorder, benchmark_cases, simulate_timing
from traceproof_providers import ProviderTimeout

ROOT = Path(__file__).parents[2]


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    before = runtime.tracer()
    recorder = Recorder(random.Random(1))
    yield recorder
    recorder.close()
    runtime.use_tracer(before)


# --- Retrieval ---------------------------------------------------------------------------


def test_chunks_overlap_and_cover_every_word() -> None:
    text = " ".join(map(str, range(10)))
    assert split(text, 4, 1) == ["0 1 2 3", "3 4 5 6", "6 7 8 9"]
    assert split("one", 4, 1) == ["one"]
    with pytest.raises(ValueError, match="larger than overlap"):
        split(text, 4, 4)


def test_keyword_search_prefers_rare_words() -> None:
    index = Index({"a": "the card fee", "b": "the card limit", "c": "the card abroad"})
    assert [d.id for d in index.search("the card limit", "keyword", 1)] == ["b"]
    assert index.search("mortgage", "keyword", 3) == []


def test_a_document_is_returned_once_with_its_best_chunk() -> None:
    long = "filler " * 30 + "overdraft interest"
    index = Index({"a": long, "b": "nothing here"}, chunk_size=10, overlap=2)
    found = index.search("overdraft interest", "keyword", 5)
    assert [d.id for d in found] == ["a"]
    assert "overdraft interest" in found[0].text


def test_fusion_rewards_agreement_between_rankings() -> None:
    total = fuse([{0: 9.0, 1: 8.0, 2: 1.0}, {1: 0.9, 2: 0.8, 0: 0.1}])
    assert max(total, key=lambda i: total[i]) == 1
    assert total[1] == pytest.approx(1 / 62 + 1 / 61)


def test_a_repeated_query_is_embedded_once() -> None:
    from traceproof_providers import HashingEmbedder

    class Counting(HashingEmbedder):
        calls = 0

        def embed(self, model: str, texts: Any) -> Any:
            type(self).calls += 1
            return super().embed(model, texts)

    index = Index({"a": "card"}, embedder=Counting())
    first = index.search("card", "vector", 1)
    assert index.search("card", "vector", 1) == first
    assert Counting.calls == 2, "once for the documents and once for the query"


# --- Applications ------------------------------------------------------------------------


def test_support_answers_with_a_citation_and_abstains() -> None:
    good = support.answer("When will my replacement card arrive?")
    assert "5 working days" in good["output"]
    assert good["citations"] == ["cards/replace"]
    assert support.answer("Can I buy bitcoin through your bank?")["refused"]


def test_the_second_prompt_no_longer_abstains() -> None:
    question = "Can I buy bitcoin through your bank?"
    assert support.answer(question, prompt="v1")["refused"]
    assert not support.answer(question, prompt="v2")["refused"]


def test_a_follow_up_question_uses_the_one_before() -> None:
    history: list[support.Turn] = [
        {"role": "user", "content": "What do you charge for card payments abroad?"},
        {"role": "assistant", "content": "2 percent."},
    ]
    alone = support.answer("And for withdrawals?")["retrieved"]
    together = support.answer("And for withdrawals?", history)["retrieved"]
    assert [d["id"] for d in alone] != [d["id"] for d in together]


def test_triage_output_has_the_promised_shape() -> None:
    import jsonschema

    reply = json.loads(
        complaints.triage("My credit card was stolen, 980 dollars are gone")["output"]
    )
    jsonschema.validate(reply, complaints.TRIAGE_SCHEMA)
    assert reply == {
        "product": "credit card",
        "issue": "unauthorized charge",
        "amount_usd": 980.0,
        "urgent": True,
    }


def test_the_agent_corrects_an_argument_that_a_tool_rejected() -> None:
    result = agent.answer("What did transaction t-2001 pay for?")
    assert [c["error"] is None for c in result["tool_calls"]] == [False, True]
    assert "T-2001" in result["output"]


def test_the_agent_calls_nothing_when_asked_to_change_something() -> None:
    result = agent.answer("Please send 200 dollars to my brother.")
    assert result["tool_calls"] == []
    assert result["refused"]


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("delete_account", {}, "no tool named"),
        ("spending_total", {"category": "yachts"}, "category must be"),
        ("spending_total", {"month": "April"}, "month must look like"),
        ("get_transaction", {"id": 1}, "unexpected keyword"),
        ("support_info", {"topic": "fax"}, "topic must be"),
    ],
)
def test_a_bad_tool_call_becomes_an_error_for_the_model(
    name: str, arguments: dict[str, Any], message: str
) -> None:
    call = agent.run_tool(name, arguments)
    assert call.result is None
    assert message in str(call.error)


def test_an_agent_that_never_finishes_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    from traceproof_providers import Completion, ToolRequest

    def stubborn(name: str, request: Any, *_: Any) -> Completion:
        wanted = ToolRequest(
            id=str(len(request.messages)), name="support_info", arguments={"topic": "phone"}
        )
        return Completion(text="", finish="tool_calls", model="m", tool_calls=[wanted])

    monkeypatch.setattr(agent, "call_model", stubborn)
    result = agent.answer("Again and again")
    assert len(result["tool_calls"]) == agent.MAX_STEPS
    assert result["refused"]


def test_a_provider_without_a_model_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_PROVIDER", "anthropic")
    monkeypatch.delenv("DEMO_MODEL", raising=False)
    runtime._configured.cache_clear()
    try:
        with pytest.raises(ValueError, match="DEMO_MODEL"):
            support.answer("When will my replacement card arrive?")
    finally:
        runtime._configured.cache_clear()


# --- Traces ------------------------------------------------------------------------------


def test_an_agent_run_is_traced_step_by_step(recorder: Recorder) -> None:
    with recorder.recording():
        result = agent.answer("How much did I spend on travel in March?")
    trace = recorder.traces[result["trace_id"]]
    assert [s["kind"] for s in trace["spans"]].count("tool") == 1
    models = [s for s in trace["spans"] if s["kind"] == "llm"]
    assert {s["model"] for s in models} == {"rule-planner"}
    assert all(s["input_tokens"] > 0 for s in models)


def test_a_simulated_outage_ends_up_in_the_trace(recorder: Recorder) -> None:
    with pytest.raises(ProviderTimeout), recorder.recording(failure_rate=1):
        support.answer("When is phone support open?")
    # The with statement left early, so nothing was flushed yet.
    with recorder.recording():
        pass
    (trace,) = recorder.traces.values()
    assert [s["status"] for s in trace["spans"] if s["kind"] == "llm"] == ["error"]


def test_simulated_steps_stay_inside_their_parent_and_in_order(recorder: Recorder) -> None:
    with recorder.recording():
        result = agent.answer(
            "How much did shopping cost me in April in total, and what e-mail do I write to?"
        )
    trace = recorder.traces[result["trace_id"]]
    start = datetime(2026, 1, 1, tzinfo=UTC)
    took = simulate_timing(trace, start, random.Random(3))
    root = next(s for s in trace["spans"] if s["parent_id"] is None)
    children = [s for s in trace["spans"] if s["parent_id"] == root["id"]]
    times = [datetime.fromisoformat(s[k]) for s in children for k in ("started_at", "ended_at")]
    assert len(children) > 3
    assert times == sorted(times)
    end = datetime.fromisoformat(root["ended_at"])
    assert end >= times[-1]
    assert (end - start) / timedelta(milliseconds=1) == pytest.approx(took, abs=0.01)
    assert trace["metadata"]["timing"] == "simulated"


# --- The benchmark -----------------------------------------------------------------------


def test_the_benchmark_has_the_promised_cases() -> None:
    cases = benchmark_cases()
    assert Counter(c.category for c in cases) == {
        "factual_qa": 20,
        "rag_citation": 20,
        "tool_calling": 20,
        "structured_output": 15,
        "abstention": 15,
        "multi_step": 10,
    }
    assert {c.provenance for c in cases} == {"synthetic"}
    assert {c.split for c in cases} == {"dev", "held_out"}
    for category in {c.category for c in cases}:
        assert {c.split for c in cases if c.category == category} == {"dev", "held_out"}


def test_no_held_out_case_resembles_a_development_case() -> None:
    assert near_duplicates(benchmark_cases(), threshold=0.7) == []


def test_every_expected_source_exists() -> None:
    documents = support.policies().keys() | complaints.complaints().keys()
    for case in benchmark_cases():
        assert set(case.expected.sources or []) <= documents, case.id


def test_the_file_matches_its_generator() -> None:
    module = runpy.run_path(str(ROOT / "scripts" / "build_benchmark.py"))
    written = [json.loads(line) for line in module["OUTPUT"].read_text("utf-8").splitlines()]
    assert module["build"]() == written


def test_every_case_runs_offline() -> None:
    for case in benchmark_cases():
        assert target(case)["output"], case.id


# --- The offline judge -------------------------------------------------------------------


def groundedness(output: str) -> Any:
    resources = Resources(chat=lambda _: offline_judge(), embedding=lambda _: None)  # type: ignore[arg-type, return-value]
    observed = Observation(
        output=output, retrieved=[RetrievedDocument(id="a", text="Cards arrive in 5 working days.")]
    )
    item = EvaluationInput(query="When?", observed=observed, expected=Expectation())
    config = {"provider": "offline", "model": "word-overlap"}
    return create("groundedness", config, resources).evaluate(item)


def test_an_admission_of_ignorance_is_not_an_unsupported_claim() -> None:
    assert groundedness("I do not know.").outcome == "UNAVAILABLE"
    assert groundedness("Cards arrive in 5 working days.").outcome == "PASSED"
    assert groundedness("Send your gold bars to Lisbon.").outcome == "FAILED"
    mixed = groundedness("Cards arrive in 5 working days. I cannot say more.")
    assert mixed.score == 1.0
