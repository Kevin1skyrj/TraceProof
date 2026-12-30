"""Comparison, gates and reports."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from traceproof_core.evaluation import EvaluationResult, Outcome
from traceproof_core.gates import ConfigError, check_gates, load_config
from traceproof_core.reports import to_html, to_json, to_junit, to_markdown, write_reports
from traceproof_core.runs import (
    CaseRun,
    Change,
    EvaluatorSpec,
    IncompatibleRuns,
    Run,
    compare,
    percentile,
    summarize,
)

P, F, U, E = Outcome.PASSED, Outcome.FAILED, Outcome.UNAVAILABLE, Outcome.ERROR
NASTY = "</pre><script>alert(1)</script>\x00\x1b | @octocat"


def result(outcome: Outcome, name: str = "exact_match") -> EvaluationResult:
    return EvaluationResult(
        evaluator=name,
        evaluator_version="1",
        outcome=outcome,
        score={P: 1.0, F: 0.0}.get(outcome),
        explanation="why",
        error="Timeout" if outcome is E else None,
    )


def case(example_id: str, *outcomes: Outcome, **extra: Any) -> CaseRun:
    names = ("exact_match", "citation_ids")
    results = [result(o, n) for o, n in zip(outcomes, names, strict=False)]
    values = {"query": "q", "output": "out", "latency_ms": 100, "cost_usd": 0.01}
    return CaseRun(example_id=example_id, results=results, **(values | extra))


def run(*cases: CaseRun, **extra: Any) -> Run:
    values = {
        "name": "r",
        "dataset": "d",
        "dataset_hash": "h",
        "source": "synthetic fixture",
        "evaluators": [EvaluatorSpec(name=n, version="1") for n in ("exact_match", "citation_ids")],
    }
    return Run(cases=list(cases), **(values | extra))


def test_case_verdicts() -> None:
    assert case("a", P, U).passed is True
    assert case("a", P, F).passed is False
    assert case("a", P, E).passed is None
    assert case("a", F, E).passed is False
    assert case("a", U).passed is None
    assert case("a", P, error="TimeoutError").passed is False


@pytest.mark.parametrize(
    ("before", "after", "change"),
    [
        (P, P, Change.PASSING),
        (P, F, Change.REGRESSION),
        (F, P, Change.FIXED),
        (F, F, Change.FAILING),
        (P, E, Change.UNDECIDED),
        (U, P, Change.UNDECIDED),
        (E, F, Change.FAILING),
    ],
)
def test_changes(before, after, change) -> None:
    [compared] = compare(run(case("a", before)), run(case("a", after))).cases
    assert compared.change is change


def test_changes_inside_an_already_failing_case_are_reported() -> None:
    [compared] = compare(run(case("a", F, P)), run(case("a", F, F))).cases
    assert (compared.change, compared.newly_failing) == (Change.FAILING, ["citation_ids"])


def test_a_measurement_that_disappears_is_reported() -> None:
    comparison = compare(run(case("a", P, P)), run(case("a", P, U)))
    assert comparison.cases[0].lost == ["citation_ids"]
    assert "1 measurements exist only in the baseline" in to_markdown(comparison, [])


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"dataset_hash": "other"}, "dataset"),
        ({"cases": [case("b", P)]}, "examples"),
        ({"evaluators": [EvaluatorSpec(name="exact_match", version="2")]}, "citation_ids, exact"),
    ],
)
def test_incompatible_runs_are_refused(change, problem) -> None:
    base = run(case("a", P))
    with pytest.raises(IncompatibleRuns, match=problem):
        compare(base, base.model_copy(update=change))


def test_percentiles_use_the_nearest_rank() -> None:
    values = [15, 20, 35, 40, 50]
    assert [percentile(values, q) for q in (0, 30, 40, 50, 95, 100)] == [15, 20, 20, 35, 50, 50]
    assert percentile([], 50) is None


def test_summary() -> None:
    summary = summarize(run(case("a", P), case("b", F, latency_ms=300), case("c", E)))
    assert (summary.passed, summary.failed, summary.undecided) == (1, 1, 1)
    assert summary.pass_rate == 0.5
    assert (summary.latency_p50_ms, summary.latency_p95_ms) == (100, 300)
    assert summary.total_cost_usd == pytest.approx(0.03)
    assert summary.total_input_tokens is None
    assert summary.evaluators["exact_match"].errors == 1
    assert summary.evaluators["citation_ids"].mean_score is None
    assert summarize(run(case("a", P), case("b", P, cost_usd=None))).total_cost_usd is None


# --- Gates -------------------------------------------------------------------------------


CONFIG = """
evaluation:
  dataset: financial-assistant-v1
  evaluators:
    - exact_match
    - {name: recall_at_k, config: {k: 3}}
  thresholds: {correctness: 0.85, max_cost_usd: 0.02, max_latency_ms: 3000, max_regressions: 0}
"""


def test_config_loads() -> None:
    config = load_config(CONFIG)
    assert [e.name for e in config.evaluators] == ["exact_match", "recall_at_k"]
    assert config.evaluators[1].config == {"k": 3}
    assert config.thresholds["max_latency_ms"] == 3000


@pytest.mark.parametrize(
    "text",
    [
        "",
        "a: [",
        "evaluation: {}",
        "evaluation: {dataset: d, treshholds: {}}",
        "evaluation: {dataset: d, thresholds: {correctness: 85}}",
        "evaluation: {dataset: d, thresholds: {max_regressions: true}}",
        "evaluation: {dataset: d, thresholds: {max_cost_usd: .nan}}",
        "evaluation: {dataset: d, evaluators: [exact_match, exact_match]}",
        "evaluation: !!python/object/apply:os.system [echo]",
    ],
)
def test_bad_config_is_rejected(text) -> None:
    with pytest.raises(ConfigError):
        load_config(text)


def test_gates() -> None:
    comparison = compare(run(case("a", P), case("b", P)), run(case("a", P), case("b", F)))
    summary = comparison.candidate_summary

    def verdicts(**thresholds: float) -> dict[str, bool]:
        return {g.name: g.passed for g in check_gates(thresholds, summary, comparison)}

    assert verdicts(exact_match=0.5, min_pass_rate=0.5, max_regressions=1) == {
        "exact_match": True,
        "min_pass_rate": True,
        "max_regressions": True,
    }
    assert not any(verdicts(exact_match=0.51, max_regressions=0, max_latency_ms=99).values())
    assert verdicts(max_cost_usd=0.01, max_evaluator_errors=0) == {
        "max_cost_usd": True,
        "max_evaluator_errors": True,
    }


def test_gates_on_unmeasured_values_fail() -> None:
    summary = summarize(run(case("a", P, cost_usd=None)))
    names = ["groundedness", "citation_ids", "max_cost_usd", "max_regressions"]
    names.append("max_unsupported_claim_rate")
    gates = check_gates(dict.fromkeys(names, 0), summary)
    assert [g.passed for g in gates] == [False] * 5
    assert all("not measured" in g.detail for g in gates)


# --- Reports -----------------------------------------------------------------------------


@pytest.fixture
def nasty():
    comparison = compare(
        run(case("a", P, query=NASTY), case("b", F)),
        run(case("a", F, query=NASTY, output=NASTY), case("b", P)),
    )
    return comparison, check_gates({"max_regressions": 0}, comparison.candidate_summary, comparison)


def test_json_report(nasty) -> None:
    report = json.loads(to_json(*nasty))
    assert report["passed"] is False
    assert (report["counts"]["regression"], report["counts"]["fixed"]) == (1, 1)
    assert report["comparison"]["candidate"]["source"] == "synthetic fixture"


def test_junit_report_is_valid_xml_with_only_new_failures(nasty) -> None:
    root = ET.fromstring(to_junit(*nasty))
    assert [s.get("failures") for s in root] == ["1", "1"]
    assert len(root.findall(".//failure")) == 2


def test_html_report_escapes_untrusted_output(nasty) -> None:
    page = to_html(*nasty)
    assert "<script" not in page
    assert "&lt;script&gt;" in page


def test_markdown_report_cannot_be_broken_by_data(nasty) -> None:
    text = to_markdown(*nasty)
    row = next(line for line in text.splitlines() if "alert" in line)
    assert row.replace("\\|", "").count("|") == 4
    assert "<script>" not in text.replace("\\<", "")
    assert "@octocat" not in text


def test_reports_are_written(nasty, tmp_path) -> None:
    paths = write_reports(*nasty, tmp_path / "new")
    assert {p.name for p in paths} == {"report.json", "junit.xml", "summary.md", "report.html"}
    assert all(p.stat().st_size for p in paths)
