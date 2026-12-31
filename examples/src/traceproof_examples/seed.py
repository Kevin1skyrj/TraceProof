"""Fills a running server with demo data: ``python -m traceproof_examples.seed``.

It uses the public API only, as any application would. The traces are real runs of the demo
applications, but rule-based stand-ins took the place of a model. Those answer in
microseconds, so the seed spreads the runs over the past days and gives each step a simulated
duration. Everything it creates says so. Never read these numbers as measurements.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import secrets
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import httpx

from traceproof import TraceProof
from traceproof_core.datasets import Example, parse_jsonl
from traceproof_core.pricing import estimate_cost
from traceproof_examples import agent, complaints, runtime, support
from traceproof_examples.benchmark import target as benchmark_target
from traceproof_providers import ProviderTimeout

BENCHMARK = Path(__file__).parents[3] / "datasets" / "benchmarks" / "traceproof-100.jsonl"
PROJECT = "Demo assistants"
SOURCE = "synthetic data, offline stand-ins, simulated timing"
# Invented, so that the cost pages have something to show. No real model costs this.
DEMO_PRICES = {
    "extractive": (Decimal("0.50"), Decimal("2.00")),
    "rule-planner": (Decimal("1.50"), Decimal("6.00")),
    "keyword-rules": (Decimal("0.20"), Decimal("0.80")),
}
PRICE_NOTE = "Invented for the demo. Not the price of any real model."
# Median duration in ms and spread (sigma of a log-normal) of each kind of step.
_TIMING = {"llm": (850, 0.45), "retrieval": (45, 0.35), "tool": (70, 0.6)}
_OWN_MS = 4
_FAILURE_RATE = 0.03
Trace = dict[str, Any]
Target = Callable[[Example], dict[str, Any]]


class Api:
    def __init__(self, url: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(base_url=f"{url}/api/v1", timeout=60, transport=transport)

    def __call__(self, method: str, path: str, body: Any = None, **options: Any) -> Any:
        for _ in range(5):
            response = self._http.request(method, path, json=body, **options)
            if response.status_code != 429:
                break
            time.sleep(min(float(response.headers.get("retry-after", 5)), 60))
        if response.is_error:
            raise SystemExit(f"{method} {path}: HTTP {response.status_code} {response.text[:500]}")
        return response.json() if response.content else None

    def sign_in(self, email: str, password: str) -> None:
        """Signs in, or registers when the account does not exist."""
        body = {"email": email, "password": password}
        response = self._http.post("/auth/login", json=body)
        if response.status_code == 401:
            response = self._http.post("/auth/register", json=body | {"name": "Demo user"})
        if response.is_error:
            raise SystemExit(
                f"Could not sign in as {email}. If the account exists, set DEMO_PASSWORD to its "
                f"password. The server said: {response.text[:300]}"
            )
        self._http.headers["Authorization"] = f"Bearer {response.json()['access_token']}"


# --- Traces ------------------------------------------------------------------------------


class Recorder:
    """Runs the applications with a client whose traces are kept instead of sent."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self.traces: dict[str, Trace] = {}
        self._client = TraceProof(
            "not-sent", "seed", transport=httpx.MockTransport(self._keep), flush_interval=60
        )

    def _keep(self, request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["traces"]
        self.traces |= {trace["id"]: trace for trace in sent}
        return httpx.Response(200, json={"accepted": len(sent), "duplicates": 0})

    @contextmanager
    def recording(self, failure_rate: float = 0.0) -> Iterator[None]:
        def maybe_fail() -> None:
            if self._rng.random() < failure_rate:
                raise ProviderTimeout("The provider did not answer in time (simulated)")

        runtime.use_tracer(self._client)
        runtime.before_model_call = maybe_fail
        try:
            yield
        finally:
            runtime.before_model_call = None
        if not self._client.flush():
            raise RuntimeError("The traces could not be collected")

    def close(self) -> None:
        self._client.shutdown()


def simulate_timing(trace: Trace, start: datetime, rng: random.Random) -> float:
    """Gives every step a plausible duration, one after another. Returns the total in ms."""
    children: dict[str | None, list[Trace]] = {}
    for span in sorted(trace["spans"], key=lambda s: s["started_at"]):
        children.setdefault(span["parent_id"], []).append(span)

    def place(span: Trace, at: float) -> float:
        own = _OWN_MS * rng.uniform(0.5, 1.5)
        end = at + own
        for child in children.get(span["id"], []):
            end = place(child, end) + own
        if timing := _TIMING.get(span["kind"]):
            median, spread = timing
            # Longer answers take longer.
            longer = 1 + (span.get("output_tokens") or 0) / 80 if span["kind"] == "llm" else 1
            end = at + median * longer * math.exp(rng.gauss(0, spread))
            if span["status"] == "error" and span["kind"] == "llm":
                end = at + 10_000  # the timeout
            elif span["kind"] == "llm":
                span["time_to_first_token_ms"] = round((end - at) * rng.uniform(0.2, 0.45), 1)
        span["started_at"] = (start + timedelta(milliseconds=at)).isoformat()
        span["ended_at"] = (start + timedelta(milliseconds=end)).isoformat()
        return end

    trace["tags"] = [*trace.get("tags", []), "demo"]
    trace["metadata"] = {"data": "synthetic", "model": "offline stand-in", "timing": "simulated"}
    return place(children[None][0], 0.0)


def _moments(count: int, days: int, now: datetime, rng: random.Random) -> list[datetime]:
    """More traffic by day than by night, and none in the future."""
    found: list[datetime] = []
    while len(found) < count:
        moment = now - timedelta(seconds=rng.uniform(300, days * 86_400))
        busy = 0.15 + 0.85 * max(
            0.0, math.sin((moment.hour + moment.minute / 60 - 6) * math.pi / 14)
        )
        if rng.random() < busy:
            found.append(moment)
    return sorted(found)


def traffic(
    recorder: Recorder, cases: list[Example], count: int, days: int, rng: random.Random
) -> list[Trace]:
    """What customers might have asked over the past days."""
    asked = {
        name: [c for c in cases if c.context["app"] == name]
        for name in ("support", "complaints", "agent")
    }
    kept: list[Trace] = []

    def run(start: datetime, call: Callable[[], dict[str, Any]]) -> dict[str, Any] | None:
        before = set(recorder.traces)
        result = None
        with recorder.recording(_FAILURE_RATE):
            try:
                result = call()
            except ProviderTimeout:
                pass  # recorded in the trace, as it would be in production
        for key in recorder.traces.keys() - before:
            simulate_timing(recorder.traces[key], start, rng)
            kept.append(recorder.traces[key])
        return result

    for number, moment in enumerate(_moments(count, days, datetime.now(UTC), rng)):
        user = f"customer-{rng.randint(1, 40):02d}"
        choice = rng.random()
        if choice < 0.45:
            history: list[support.Turn] = []
            session = f"chat-{number:04d}"
            for turn in range(rng.choice([1, 1, 2, 3])):
                question = rng.choice(asked["support"]).query
                reply = run(
                    moment + timedelta(seconds=45 * turn),
                    partial(support.answer, question, history, session_id=session, user_id=user),
                )
                if reply is None:
                    break
                history = [
                    *history,
                    {"role": "user", "content": question},
                    {"role": "assistant", "content": reply["output"]},
                ]
        elif choice < 0.75:
            question = rng.choice(asked["complaints"]).query
            run(moment, partial(complaints.answer, question, user_id=user))
        else:
            question = rng.choice(asked["agent"]).query
            run(moment, partial(agent.answer, question, user_id=user))
    return kept


# --- Experiments -------------------------------------------------------------------------


def recorded_outputs(
    recorder: Recorder, cases: list[Example], target: Target, rng: random.Random
) -> tuple[dict[str, Any], list[Trace]]:
    """Runs a target on each case. Returns the outputs and the traces they point to."""
    outputs = {}
    with recorder.recording():
        for case in cases:
            outputs[case.id] = target(case)
    traces = []
    start = datetime.now(UTC) - timedelta(minutes=30)
    for output in outputs.values():
        trace = recorder.traces[output["trace_id"]]
        took = simulate_timing(trace, start, rng)
        start += timedelta(milliseconds=took)
        calls = [s for s in trace["spans"] if s["kind"] == "llm"]
        cost = 0.0
        for call in calls:
            price = DEMO_PRICES[call["model"]]
            cost += float(estimate_cost(call["input_tokens"], call["output_tokens"], *price) or 0)
        output |= {
            "latency_ms": took,
            "input_tokens": sum(c["input_tokens"] for c in calls),
            "output_tokens": sum(c["output_tokens"] for c in calls),
            "cost_usd": cost,
        }
        traces.append(trace)
    return outputs, traces


def with_documents(case: Example) -> dict[str, Any]:
    """A case whose documents are fixed, so that only the prompt differs between runs."""
    found = support._index().search(case.query, "keyword", support.TOP_K)
    row = case.model_dump(mode="json")
    row["context"] = {"documents": [d.model_dump() for d in found]}
    row["criteria"] = []
    return row


def benchmark_cases() -> list[Example]:
    return parse_jsonl(BENCHMARK.read_text("utf-8"))


def seed(api: Api, *, traces: int, days: int, wait: float) -> str:
    """Creates the demo project. Returns its id."""
    rng = random.Random(11)  # noqa: S311
    for project in api("GET", "/projects?limit=100")["items"]:
        if project["name"] == PROJECT:
            print("The demo project exists already. Delete it to create it again.")
            return str(project["id"])
    workspace = next(w for w in api("GET", "/workspaces") if w["role"] in ("owner", "admin"))
    for model, (into, out) in DEMO_PRICES.items():
        body = {
            "provider": "offline",
            "name": model,
            "input_usd_per_million": str(into),
            "output_usd_per_million": str(out),
            "price_source": PRICE_NOTE,
        }
        api("PUT", f"/workspaces/{workspace['id']}/models", body)
    description = "Synthetic data from offline stand-ins, not from a real model"
    body = {"workspace_id": workspace["id"], "name": PROJECT, "description": description}
    project_id = str(api("POST", "/projects", body)["id"])

    def send(batch: list[Trace]) -> None:
        for i in range(0, len(batch), 50):
            api("POST", f"/traces/batch?project_id={project_id}", {"traces": batch[i : i + 50]})

    cases = benchmark_cases()
    recorder = Recorder(rng)
    try:
        sent = traffic(recorder, cases, traces, days, rng)
        send(sent)
        print(f"Sent {len(sent)} traces")
        jobs = _experiments(api, project_id, recorder, cases, rng, send)
        _feedback(api, project_id, rng)
    except BaseException:
        # Half a demo would stop the next attempt, which looks for the project's name.
        api("DELETE", f"/projects/{project_id}")
        raise
    finally:
        recorder.close()
    _finish(api, jobs, wait)
    return project_id


Job = dict[str, Any]


def _experiments(
    api: Api,
    project_id: str,
    recorder: Recorder,
    cases: list[Example],
    rng: random.Random,
    send: Callable[[list[Trace]], None],
) -> dict[str, Job]:
    def dataset(name: str, about: str, examples: list[Any]) -> str:
        rows = [e if isinstance(e, dict) else e.model_dump(mode="json") for e in examples]
        body = {"project_id": project_id, "name": name, "description": about, "examples": rows}
        return str(api("POST", "/datasets", body)["versions"][0]["id"])

    def start(name: str, dataset_version: str, evaluators: list[Any], **more: Any) -> Job:
        outputs = more.pop("outputs", None)
        body = {
            "project_id": project_id,
            "name": name,
            "dataset_version_id": dataset_version,
            "target": {"kind": "recorded"},
            "evaluators": [{"name": e} if isinstance(e, str) else e for e in evaluators],
            "source": SOURCE,
        }
        experiment = api("POST", "/experiments", body | more)
        job: Job = api("POST", f"/experiments/{experiment['id']}/run", {"outputs": outputs})
        return job

    jobs: dict[str, Job] = {}

    # 1. A prompt that lost one line, run by the server itself.
    questions = [c for c in cases if c.context["app"] == "support"]
    version = dataset(
        "Support questions",
        "Questions about the policies of an invented bank, some without an answer",
        [with_documents(c) for c in questions],
    )
    body = {"project_id": project_id, "name": "Support answer", "content": support.PROMPTS["v1"]}
    prompt = api("POST", "/prompts", body)
    body = {"content": support.PROMPTS["v2"], "note": "Shorter"}
    shorter = api("POST", f"/prompts/{prompt['id']}/versions", body)
    judge = {"name": "groundedness", "config": {"provider": "offline", "model": "word-overlap"}}
    for label, prompt_version in (("v1", prompt["latest"]["id"]), ("v2", shorter["id"])):
        jobs[f"prompt {label}"] = start(
            f"Support prompt {label}",
            version,
            ["contains", "refusal", judge],
            prompt_version_id=prompt_version,
            target={
                "kind": "llm",
                "provider": "offline",
                "model": "extractive",
                "refusal_marker": "do not know",
            },
        )

    # 2. Three ways to retrieve, run by the application, which sends the traces too.
    questions = [c for c in cases if c.context["app"] == "complaints"]
    version = dataset(
        "Complaint questions", "Questions about invented consumer complaints", questions
    )
    checks = [
        "contains",
        "refusal",
        "citation_ids",
        "citation_validity",
        "reciprocal_rank",
        {"name": "recall_at_k", "config": {"k": 4}},
    ]
    for method in ("keyword", "vector", "hybrid"):

        def target(example: Example, method: Any = method) -> dict[str, Any]:
            return complaints.answer(example.query, method=method)

        outputs, sent = recorded_outputs(recorder, questions, target, rng)
        send(sent)
        jobs[method] = start(
            f"Complaints, {method} search",
            version,
            checks,
            outputs=outputs,
            retrieval={"method": method, "chunk_size": 60, "top_k": 4},
        )

    # 3. The whole benchmark.
    version = dataset("TraceProof benchmark", "100 synthetic cases in six categories", cases)
    outputs, sent = recorded_outputs(recorder, cases, benchmark_target, rng)
    send(sent)
    every = [
        *checks,
        "tool_selection",
        "tool_arguments",
        "tool_sequence",
        "unnecessary_tool_calls",
        "json_valid",
        "json_schema",
    ]
    jobs["benchmark"] = start("Benchmark, offline baseline", version, every, outputs=outputs)
    print(f"Started {len(jobs)} evaluation runs")
    return jobs


def _feedback(api: Api, project_id: str, rng: random.Random) -> None:
    page = api("GET", f"/traces?project_id={project_id}&limit=100&status=ok&tag=support")
    notes = {
        "correct": (1.0, ["Right and to the point.", "", "This is what the policy says."]),
        "partly correct": (0.5, ["Correct, but it leaves out where to do it."]),
        "incorrect": (0.0, ["This is a different policy.", "It should have said yes."]),
    }
    for trace in rng.sample(page["items"], min(12, len(page["items"]))):
        label = rng.choices(list(notes), [7, 2, 3])[0]
        score, comments = notes[label]
        body = {
            "trace_id": trace["id"],
            "label": label,
            "score": score,
            # Drawn at random. Nobody read these answers.
            "comment": f"{rng.choice(comments)} (invented for the demo)".strip(),
        }
        api("POST", f"/feedback?project_id={project_id}", body)


def _finish(api: Api, jobs: dict[str, Job], wait: float) -> None:
    deadline = time.monotonic() + wait
    open_jobs = dict(jobs)
    while open_jobs and time.monotonic() < deadline:
        time.sleep(1)
        for name, job in list(open_jobs.items()):
            state = api("GET", f"/evaluations/{job['id']}?limit=1")["status"]
            if state not in ("QUEUED", "RUNNING"):
                print(f"  {name}: {state}")
                del open_jobs[name]
    if open_jobs:
        print("Some runs are not finished. Is a worker running? They continue when one is.")
        return
    for before, after, gates in (
        ("prompt v1", "prompt v2", {"max_regressions": 0, "refusal": 0.9}),
        ("keyword", "hybrid", {"max_regressions": 1, "citation_validity": 1}),
    ):
        body = {
            "baseline_run_id": jobs[before]["experiment_run_id"],
            "candidate_run_id": jobs[after]["experiment_run_id"],
            "thresholds": gates,
        }
        report = api("POST", "/experiments/compare", body)
        print(f"  Report {before} to {after}: gates {'passed' if report['passed'] else 'failed'}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Creates a demo project on a running server")
    parser.add_argument(
        "--url", default=os.environ.get("TRACEPROOF_ENDPOINT", "http://localhost:8000")
    )
    parser.add_argument("--email", default="demo@example.com")
    parser.add_argument("--traces", type=int, default=400, help="how many visits to simulate")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--wait", type=float, default=120, help="seconds to wait for a worker")
    args = parser.parse_args()
    # Not an option of the command line, where other users of the machine could read it.
    password = os.environ.get("DEMO_PASSWORD")
    generated = password is None
    password = password or secrets.token_urlsafe(12)
    api = Api(args.url.rstrip("/"))
    api.sign_in(args.email, password)
    seed(api, traces=args.traces, days=args.days, wait=args.wait)
    print(f"Sign in as {args.email}" + (f" with the password {password}" if generated else ""))


if __name__ == "__main__":
    main()
