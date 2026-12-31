"""``traceproof``: evaluate, compare and gate LLM applications from the command line.

Exit codes: 0 when every gate passed, 1 when a gate failed, 2 when the input or the
configuration is wrong. CI can therefore tell a quality problem from a broken pipeline.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from traceproof_cli.outputs import parse_outputs
from traceproof_cli.remote import Server
from traceproof_core.datasets import Example, near_duplicates, parse_jsonl
from traceproof_core.gates import EvaluationConfig, GateResult, check_gates, load_config
from traceproof_core.reports import number, to_html, to_junit, to_markdown, write_reports
from traceproof_core.runs import Change, Comparison, Run, compare, summarize
from traceproof_evaluators.runner import Target, TargetOutput, call_target, run_dataset
from traceproof_evaluators.setup import build_evaluators

PASSED, GATE_FAILED, BAD_INPUT = 0, 1, 2


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_target(spec: str) -> Target:
    """``package.module:function`` or ``path/to/file.py:function``."""
    location, _, name = spec.rpartition(":")
    if not location or not name:
        raise ValueError(f"Expected module:function, got {spec!r}")
    if location.endswith(".py"):
        path = Path(location).resolve()
        module_spec = importlib.util.spec_from_file_location(path.stem, path)
        if not path.is_file() or module_spec is None or module_spec.loader is None:
            raise ValueError(f"No such file: {location}")
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[path.stem] = module  # dataclasses in the file look their module up here
        module_spec.loader.exec_module(module)
    else:
        module = importlib.import_module(location)
    target = getattr(module, name, None)
    if not callable(target):
        raise ValueError(f"{location} has no function named {name!r}")
    return cast(Target, target)


def _evaluate(config: EvaluationConfig, args: argparse.Namespace) -> Run:
    if not config.evaluators:
        raise ValueError("The configuration lists no evaluators")
    path = args.dataset or args.config.parent / config.dataset
    examples = parse_jsonl(read(path))
    if args.split:
        examples = [e for e in examples if e.split == args.split]
        if not examples:
            raise ValueError(f"The dataset has no {args.split} examples")
    produce: Callable[[Example], TargetOutput]
    if args.outputs:
        outputs = parse_outputs(read(args.outputs))
        missing = [e.id for e in examples if e.id not in outputs]
        if missing:
            raise ValueError(f"No recorded output for: {', '.join(missing[:10])}")
        produce = lambda example: outputs[example.id]  # noqa: E731
        origin = args.outputs.name
    else:
        target = load_target(args.target)
        produce = lambda example: call_target(target, example)  # noqa: E731
        origin = args.target
    return run_dataset(
        examples,
        produce,
        build_evaluators(config),
        name=args.name or origin,
        dataset=path.stem,
        source=args.source,
        config={"origin": origin, "split": args.split},
        concurrency=args.concurrency,
    )


def _save_run(run: Run, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=2), encoding="utf-8", newline="\n")


def _print_gates(gates: list[GateResult]) -> int:
    for gate in gates:
        print(f"  {'pass' if gate.passed else 'FAIL'}  {gate.name}: {gate.detail}")
    return PASSED if all(g.passed for g in gates) else GATE_FAILED


def _print_comparison(comparison: Comparison) -> None:
    counts = ", ".join(f"{comparison.count(c)} {c.value}" for c in Change)
    print(f"{comparison.baseline.name} -> {comparison.candidate.name}: {counts}")
    if comparison.lost_measurements:
        print(f"  {comparison.lost_measurements} measurements exist only in the baseline")
    for case in comparison.cases:
        if case.change is Change.REGRESSION:
            print(f"  regression {case.example_id}: {', '.join(case.newly_failing) or 'crashed'}")


def evaluate(args: argparse.Namespace) -> int:
    config = load_config(read(args.config))
    run = _evaluate(config, args)
    _save_run(run, args.out)
    summary = summarize(run)
    rate = number(None if summary.pass_rate is None else summary.pass_rate * 100, "%", 1)
    print(f"{run.name}: {summary.passed} passed, {summary.failed} failed,", end=" ")
    print(f"{summary.undecided} undecided ({rate} of decided cases)")
    for name, e in summary.evaluators.items():
        counts = f"{e.passed} passed, {e.failed} failed, {e.unavailable} unavailable"
        print(f"  {name}: mean {number(e.mean_score)}; {counts}, {e.errors} errors")
    print(f"Saved to {args.out}")
    # Without a baseline a limit on regressions has no meaning, so it is left to `compare`.
    limits = {k: v for k, v in config.thresholds.items() if k != "max_regressions"}
    return _print_gates(check_gates(limits, summary)) if args.gate else PASSED


def compare_runs(args: argparse.Namespace) -> int:
    config = load_config(read(args.config)) if args.config else None
    baseline = Run.model_validate_json(read(args.baseline))
    return _compare(baseline, Run.model_validate_json(read(args.candidate)), config, args.out)


def _compare(baseline: Run, candidate: Run, config: EvaluationConfig | None, out: Path) -> int:
    comparison = compare(baseline, candidate)
    thresholds = config.thresholds if config else {}
    gates = check_gates(thresholds, comparison.candidate_summary, comparison)
    _print_comparison(comparison)
    write_reports(comparison, gates, out)
    status = _print_gates(gates)
    print(f"Reports are in {out}")
    return status


def ci(args: argparse.Namespace) -> int:
    config = load_config(read(args.config))
    if not config.thresholds:
        raise ValueError("The configuration sets no thresholds, so CI could never fail")
    baseline = Run.model_validate_json(read(args.baseline))
    candidate = _evaluate(config, args)
    _save_run(candidate, args.out / "candidate.json")
    return _compare(baseline, candidate, config, args.out)


def report(args: argparse.Namespace) -> int:
    saved = json.loads(read(args.report))
    comparison = Comparison.model_validate(saved["comparison"])
    gates = [GateResult.model_validate(g) for g in saved["gates"]]
    render = {"markdown": to_markdown, "html": to_html, "junit": to_junit}[args.format]
    text = render(comparison, gates)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        print(text)
    return PASSED


def check_dataset(args: argparse.Namespace) -> int:
    examples = parse_jsonl(read(args.dataset))
    held_out = sum(e.split == "held_out" for e in examples)
    print(f"{len(examples)} examples, {held_out} held out")
    leaks = near_duplicates(examples, args.similarity, across_splits_only=True)
    for a, b, score in leaks:
        print(f"  {a} and {b} are in different splits but {score:.0%} alike")
    return GATE_FAILED if leaks else PASSED


def import_dataset(args: argparse.Namespace) -> int:
    name = args.name or args.dataset.stem
    examples = parse_jsonl(read(args.dataset))
    with Server() as server:
        known = server.find_dataset(name)
        if known is None:
            version = server.import_dataset(name, args.dataset.read_bytes())["versions"][0]
        else:
            body = {"examples": [e.model_dump(mode="json") for e in examples]}
            version = server.call("POST", f"/datasets/{known['id']}/versions", json=body)
    print(f"{name}: version {version['version']}, {version['example_count']} examples")
    print(f"dataset version id: {version['id']}")
    return PASSED


def run_experiment(args: argparse.Namespace) -> int:
    config = load_config(read(args.config)) if args.config else None
    if config and not args.baseline:
        raise ValueError("--config sets gates, which need --baseline to compare with")
    with Server() as server:
        outputs = None
        if args.outputs:
            outputs = parse_outputs(read(args.outputs))
        elif args.target:
            target, examples = load_target(args.target), server.examples(args.experiment)
            with ThreadPoolExecutor(args.concurrency) as pool:
                produced = pool.map(lambda e: call_target(target, e), examples)
                outputs = {e.id: output for e, output in zip(examples, produced, strict=True)}
        job = server.start(args.experiment, outputs, args.idempotency_key)
        print(f"run id: {job['experiment_run_id']}")
        job = server.wait(job, args.timeout)
        print(f"{job['status']}: {job['completed_items']} evaluated, {job['failed_items']} failed")
        if job["status"] in ("FAILED", "CANCELLED"):
            raise ValueError(
                f"The run ended as {job['status']}: {job['error'] or 'no reason given'}"
            )
        if not args.baseline:
            return PASSED
        body = {
            "baseline_run_id": args.baseline,
            "candidate_run_id": job["experiment_run_id"],
            "thresholds": config.thresholds if config else {},
        }
        result = server.call("POST", "/experiments/compare", json=body)
    _print_comparison(Comparison.model_validate(result["comparison"]))
    print(f"report id: {result['report_id']}")
    return _print_gates([GateResult.model_validate(g) for g in result["gates"]])


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="traceproof", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    commands = parser.add_subparsers(required=True, metavar="command")

    running = argparse.ArgumentParser(add_help=False)
    running.add_argument("--config", type=Path, required=True, help="YAML with an evaluation key")
    running.add_argument("--dataset", type=Path, help="overrides the dataset in the config")
    running.add_argument("--split", choices=["dev", "held_out"])
    origin = running.add_mutually_exclusive_group(required=True)
    origin.add_argument("--outputs", type=Path, help="JSONL with recorded outputs")
    origin.add_argument("--target", help="module:function or file.py:function to call")
    running.add_argument("--name", help="label for this run")
    running.add_argument(
        "--source",
        default="not stated",
        help='what was measured, for example "synthetic fixture"; shown in every report',
    )
    running.add_argument("--concurrency", type=int, default=4, choices=range(1, 65), metavar="N")

    command = commands.add_parser("evaluate", parents=[running], help="evaluate one version")
    command.add_argument("--out", type=Path, default=Path("report/run.json"))
    command.add_argument("--gate", action="store_true", help="also apply the thresholds")
    command.set_defaults(action=evaluate)

    command = commands.add_parser("compare", help="compare two saved runs")
    command.add_argument("--baseline", type=Path, required=True)
    command.add_argument("--candidate", type=Path, required=True)
    command.add_argument("--config", type=Path, help="apply the thresholds in this file")
    command.add_argument("--out", type=Path, default=Path("report"))
    command.set_defaults(action=compare_runs)

    command = commands.add_parser(
        "ci", parents=[running], help="evaluate, compare with a baseline and apply the gates"
    )
    command.add_argument("--baseline", type=Path, required=True, help="a saved run")
    command.add_argument("--out", type=Path, default=Path("report"))
    command.set_defaults(action=ci)

    command = commands.add_parser("report", help="render a saved report.json again")
    command.add_argument("report", type=Path)
    command.add_argument("--format", choices=["markdown", "html", "junit"], default="markdown")
    command.add_argument("--out", type=Path)
    command.set_defaults(action=report)

    datasets = commands.add_parser("datasets", help="work with dataset files")
    actions = datasets.add_subparsers(required=True, metavar="action")
    command = actions.add_parser("check", help="validate a file and look for leaks between splits")
    command.add_argument("dataset", type=Path)
    command.add_argument("--similarity", type=float, default=0.8)
    command.set_defaults(action=check_dataset)
    command = actions.add_parser(
        "import", help="upload a file; a known name gets a new version (needs a server)"
    )
    command.add_argument("dataset", type=Path)
    command.add_argument("--name", help="defaults to the file name")
    command.set_defaults(action=import_dataset)

    experiments = commands.add_parser("experiments", help="work with experiments on a server")
    actions = experiments.add_subparsers(required=True, metavar="action")
    command = actions.add_parser("run", help="run an experiment, wait and optionally compare")
    command.add_argument("experiment", help="the experiment's id")
    origin = command.add_mutually_exclusive_group()
    origin.add_argument("--outputs", type=Path, help="JSONL with recorded outputs")
    origin.add_argument("--target", help="module:function or file.py:function to call")
    command.add_argument("--concurrency", type=int, default=4, choices=range(1, 65), metavar="N")
    command.add_argument("--idempotency-key", help="repeating a key returns the same run")
    command.add_argument("--timeout", type=float, default=1_800, help="seconds to wait")
    command.add_argument("--baseline", metavar="RUN_ID", help="compare with this run")
    command.add_argument("--config", type=Path, help="apply the thresholds in this file")
    command.set_defaults(action=run_experiment)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return cast(int, args.action(args))
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        problem = f"{exc.title}: {'.'.join(map(str, first['loc']))}: {first['msg']}"
    except (ValueError, KeyError, OSError, ImportError) as exc:
        problem = f"{type(exc).__name__}: {exc}"
    print(f"error: {problem}", file=sys.stderr)
    return BAD_INPUT


if __name__ == "__main__":
    raise SystemExit(main())
