"""The command line, run the way CI runs it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from traceproof_cli.main import main
from traceproof_core.evaluation import Outcome
from traceproof_core.runs import Run

ROOT = Path(__file__).parents[2]
LEGACY = ROOT / "legacy" / "examples"
FIXTURE = ROOT / "examples" / "prompt-regression"
LEGACY_CONFIG = """
evaluation:
  dataset: unused
  evaluators: [normalized_match, tool_selection, citation_ids, refusal]
  thresholds: {max_regressions: 0}
"""


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def evaluate(tmp_path: Path, target: str, *extra: Any) -> int:
    config = ["--config", FIXTURE / "traceproof.yaml", "--target", f"{FIXTURE / 'app.py'}:{target}"]
    return main(
        [str(a) for a in ("evaluate", *config, "--out", tmp_path / f"{target}.json", *extra)]
    )


def ci(tmp_path: Path, target: str) -> int:
    config = ["--config", FIXTURE / "traceproof.yaml", "--target", f"{FIXTURE / 'app.py'}:{target}"]
    baseline = ["--baseline", tmp_path / "good.json", "--out", tmp_path / "report"]
    return main([str(a) for a in ("ci", *config, *baseline)])


def test_the_new_engine_reproduces_the_original_tools_verdicts(tmp_path) -> None:
    config = write(tmp_path / "c.yaml", LEGACY_CONFIG)
    for name in ("baseline", "candidate"):
        data = ["--dataset", LEGACY / "cases.jsonl", "--outputs", LEGACY / f"{name}.jsonl"]
        out = ["--config", config, "--out", tmp_path / f"{name}.json"]
        assert main([str(a) for a in ("evaluate", *data, *out)]) == 0
    runs = [tmp_path / "baseline.json", tmp_path / "candidate.json"]
    args = ["compare", "--baseline", runs[0], "--candidate", runs[1], "--config", config]
    assert main([str(a) for a in (*args, "--out", tmp_path)]) == 1
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    changed = {
        kind: [c["example_id"] for c in report["comparison"]["cases"] if c["change"] == kind]
        for kind in ("regression", "fixed", "failing")
    }
    assert changed == {
        "regression": ["D05", "F04", "F05"],
        "fixed": ["D01", "F01"],
        "failing": ["F06"],
    }
    summaries = [report["comparison"][f"{n}_summary"]["passed"] for n in ("baseline", "candidate")]
    assert summaries == [9, 8]


def test_a_planted_prompt_regression_fails_ci(tmp_path, capsys) -> None:
    assert evaluate(tmp_path, "good", "--gate") == 0
    assert ci(tmp_path, "good") == 0
    capsys.readouterr()
    assert ci(tmp_path, "bad") == 1
    printed = capsys.readouterr().out
    assert "FAIL  max_regressions" in printed
    report = json.loads((tmp_path / "report" / "report.json").read_text(encoding="utf-8"))
    broken = [c for c in report["comparison"]["cases"] if c["change"] == "regression"]
    assert {c["example_id"] for c in broken} == {"mortgage", "crypto", "branch"}
    assert all("refusal" in c["newly_failing"] for c in broken)


def test_targets_never_see_the_expected_answers(tmp_path) -> None:
    code = "def spy(example):\n    return repr(example.expected) + repr(example.criteria)\n"
    target = f"{write(tmp_path / 'spy.py', code)}:spy"
    config = ["--config", FIXTURE / "traceproof.yaml", "--target", target]
    assert main([str(a) for a in ("evaluate", *config, "--out", tmp_path / "r.json")]) == 0
    run = Run.model_validate_json((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert all("25 dollars" not in c.output for c in run.cases)
    assert "answer=None" in run.cases[0].output


def test_a_crashing_target_fails_its_case_and_not_the_run(tmp_path) -> None:
    code = "def crash(example):\n    raise RuntimeError('secret detail')\n"
    target = f"{write(tmp_path / 'crash.py', code)}:crash"
    config = ["--config", FIXTURE / "traceproof.yaml", "--target", target]
    assert (
        main([str(a) for a in ("evaluate", *config, "--out", tmp_path / "r.json", "--gate")]) == 1
    )
    text = (tmp_path / "r.json").read_text(encoding="utf-8")
    assert "secret detail" not in text
    run = Run.model_validate_json(text)
    assert all(c.passed is False and c.error == "RuntimeError" for c in run.cases)


def test_model_based_evaluators_run_offline(tmp_path) -> None:
    offline = "{provider: offline, model: heuristic}"
    names = ("groundedness", "embedding_similarity", "retrieval_relevance")
    listed = "".join(f"\n    - {{name: {n}, config: {offline}}}" for n in names)
    text = (
        f"evaluation:\n  dataset: {(FIXTURE / 'cases.jsonl').as_posix()}\n  evaluators:{listed}\n"
    )
    config = write(tmp_path / "c.yaml", text)
    target = f"{FIXTURE / 'app.py'}:good"
    args = ["evaluate", "--config", config, "--target", target, "--out", tmp_path / "r.json"]
    assert main([str(a) for a in args]) == 0
    run = Run.model_validate_json((tmp_path / "r.json").read_text(encoding="utf-8"))
    results = {r.evaluator: r for r in run.cases[0].results}
    assert results["groundedness"].score == 1  # the answer quotes a retrieved document
    assert "not a model judgement" in results["groundedness"].explanation
    assert not any(r.outcome is Outcome.ERROR for c in run.cases for r in c.results)


@pytest.mark.parametrize(
    ("evaluator", "problem"),
    [
        ("nope", "Unknown evaluator"),
        ("{name: recall_at_k, config: {k: 0}}", "RecallAtK: k"),
        ("{name: relevance, config: {provider: anthropic, model: m}}", "ANTHROPIC_API_KEY"),
        ("{name: relevance, config: {provider: nope, model: m}}", "Unknown provider"),
    ],
)
def test_configuration_problems_exit_with_2(
    tmp_path, capsys, monkeypatch, evaluator, problem
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    dataset = (FIXTURE / "cases.jsonl").as_posix()
    text = f"evaluation:\n  dataset: {dataset}\n  evaluators:\n    - {evaluator}\n"
    config = write(tmp_path / "c.yaml", text)
    target = f"{FIXTURE / 'app.py'}:good"
    args = ["evaluate", "--config", config, "--target", target, "--out", tmp_path / "r.json"]
    assert main([str(a) for a in args]) == 2
    assert problem in capsys.readouterr().err
    assert not (tmp_path / "r.json").exists()


@pytest.mark.parametrize("target", ["missing.py:f", "no_such_module:f", "json:nope", "json"])
def test_bad_targets_exit_with_2(tmp_path, target) -> None:
    config = str(FIXTURE / "traceproof.yaml")
    assert main(["evaluate", "--config", config, "--target", target, "--out", str(tmp_path)]) == 2


def test_missing_outputs_are_refused(tmp_path, capsys) -> None:
    outputs = write(tmp_path / "o.jsonl", '{"id": "late-fee", "output": "25 dollars"}\n')
    config = str(FIXTURE / "traceproof.yaml")
    assert main(["evaluate", "--config", config, "--outputs", str(outputs)]) == 2
    assert "No recorded output for: abroad" in capsys.readouterr().err


def test_reports_can_be_rendered_again(tmp_path, capsys) -> None:
    evaluate(tmp_path, "good")
    ci(tmp_path, "bad")
    page = tmp_path / "again.html"
    saved = str(tmp_path / "report" / "report.json")
    assert main(["report", saved, "--format", "html", "--out", str(page)]) == 0
    original = (tmp_path / "report" / "report.html").read_text(encoding="utf-8")
    assert page.read_text(encoding="utf-8") == original


def test_dataset_check_finds_leaks(tmp_path) -> None:
    assert main(["datasets", "check", str(FIXTURE / "cases.jsonl")]) == 0
    rows = [
        {"id": s, "query": "Who owns the design folder", "provenance": "synthetic", "split": s}
        for s in ("dev", "held_out")
    ]
    leaky = write(tmp_path / "d.jsonl", "\n".join(map(json.dumps, rows)))
    assert main(["datasets", "check", str(leaky)]) == 1
