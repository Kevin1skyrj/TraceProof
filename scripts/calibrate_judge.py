"""Compares a groundedness judge with hand-written labels, and with itself.

    uv run python scripts/calibrate_judge.py
    uv run python scripts/calibrate_judge.py --provider anthropic --model claude-opus-5-6 --yes

The labels in datasets/judge/ were written together with the cases by one person. They show
which kinds of mistakes a judge misses. They are too few to prove that a judge is good.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from traceproof_core.evaluation import (
    EvaluationInput,
    Expectation,
    Observation,
    RetrievedDocument,
)
from traceproof_evaluators.calibration import LabelledCase, calibrate
from traceproof_evaluators.registry import create
from traceproof_evaluators.setup import resources_from_environment

DATA = Path(__file__).parents[1] / "datasets" / "judge" / "groundedness.jsonl"


def labelled(path: Path = DATA) -> list[LabelledCase]:
    cases = []
    for line in path.read_text("utf-8").splitlines():
        row = json.loads(line)
        observed = Observation(
            output=row["output"], retrieved=[RetrievedDocument(id="source", text=row["context"])]
        )
        item = EvaluationInput(query=row["query"], observed=observed, expected=Expectation())
        cases.append(LabelledCase(row["id"], item, row["should_pass"]))
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", default="offline")
    parser.add_argument("--model", default="word-overlap")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--threshold", type=float, default=1.0)
    parser.add_argument("--yes", action="store_true", help="confirm calls that cost money")
    args = parser.parse_args()
    cases = labelled()
    if args.provider not in ("offline", "ollama") and not args.yes:
        calls = len(cases) * args.repeats
        print(f"This makes {calls} paid calls to {args.provider}. Add --yes to confirm.")
        return 2
    config = {"provider": args.provider, "model": args.model, "threshold": args.threshold}
    judge = create("groundedness", config, resources_from_environment())
    report = calibrate(judge, cases, args.repeats)

    def share(value: float | None) -> str:
        return "unknown" if value is None else f"{value:.2f}"

    print(f"Judge: {args.provider}/{args.model}, threshold {args.threshold}")
    print(f"Cases: {report.cases}, each judged {report.repeats} times")
    print(f"Same verdict every time: {share(report.self_consistency)}")
    print(f"Agreement with labels:   {share(report.accuracy)}")
    print(f"Cohen's kappa:           {share(report.cohens_kappa)}")
    print(f"Runs without a verdict:  {report.unmeasured_runs}")
    print(f"Passed, but should fail: {', '.join(report.false_passes) or 'none'}")
    print(f"Failed, but should pass: {', '.join(report.false_failures) or 'none'}")
    print(f"Unstable:                {', '.join(report.unstable) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
