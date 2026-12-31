"""Measures speed on this machine and writes the numbers as JSON and as a Markdown table.

    BENCH_DATABASE_URL=postgresql://... uv run python scripts/benchmark.py --out results.json

It creates a database of its own on that server and drops it afterwards. Run it on an idle
machine. No model is called: model latency is a fixed wait, and marked as simulated.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psutil
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from traceproof import TraceProof
from traceproof_core.runs import percentile
from traceproof_database.migrate import alembic_config, normalize_url
from traceproof_evaluators.registry import create
from traceproof_evaluators.runner import call_target, evaluate_output
from traceproof_evaluators.setup import resources_from_environment
from traceproof_examples import complaints, runtime, support
from traceproof_examples.benchmark import target
from traceproof_examples.retrieval import Index
from traceproof_examples.seed import Recorder, benchmark_cases, with_documents
from traceproof_observability.logs import configure_logging
from traceproof_providers import Completion, CompletionRequest, ScriptedProvider
from traceproof_providers.offline import extractive_model
from traceproof_worker.execute import execute_job

CLIENTS = 8
MODEL_WAIT = 0.2
EVALUATORS = [
    "contains", "refusal", "citation_ids", "citation_validity", "recall_at_k", "reciprocal_rank",
    "tool_selection", "tool_arguments", "tool_sequence", "unnecessary_tool_calls", "json_valid",
    "json_schema",
]  # fmt: skip
Numbers = dict[str, float]
results: dict[str, Any] = {}


def record(section: str, name: str, **numbers: float) -> None:
    rounded = {k: float(f"{v:.4g}") for k, v in numbers.items()}
    results.setdefault(section, {})[name] = rounded
    print(f"{section:12} {name:44} {rounded}", flush=True)


def spread(milliseconds: list[float]) -> Numbers:
    return {f"p{p}_ms": percentile(milliseconds, p) or 0.0 for p in (50, 95, 99)}


def timed(call: Callable[[], Any], times: int) -> list[float]:
    found = []
    for _ in range(times):
        started = time.perf_counter()
        call()
        found.append((time.perf_counter() - started) * 1000)
    return found


# --- SDK ---------------------------------------------------------------------------------


def sdk() -> None:
    def accept(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accepted": 50, "duplicates": 0, "rejected": []})

    def application(client: TraceProof) -> None:
        with client.trace("question") as root:
            root.set_input({"question": "When does my card arrive?"})
            with client.span("search", kind="retrieval") as span:
                span.set_output({"documents": [{"id": "a", "text": "word " * 60}]})
            with client.span("answer", kind="llm") as span:
                span.set_model("m", provider="p")
                span.set_usage(input_tokens=100, output_tokens=20)
                span.set_output("In five days.")

    for name, options in (("enabled", {}), ("sampled out", {"sample_rate": 0.0})):
        client = TraceProof(
            "k", "bench", transport=httpx.MockTransport(accept), max_queue_size=50_000, **options
        )
        application(client)
        rounds = timed(lambda c=client: [application(c) for _ in range(200)], 25)
        client.shutdown()
        record("sdk", f"trace with 3 spans, {name}", us_per_trace=statistics.median(rounds) * 5)


# --- API ---------------------------------------------------------------------------------


@contextmanager
def server(database_url: str) -> Iterator[tuple[str, psutil.Process]]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {
        "TRACEPROOF_DATABASE_URL": database_url,
        "TRACEPROOF_JWT_SECRET": uuid.uuid4().hex,
        "TRACEPROOF_LOG_LEVEL": "ERROR",
        "TRACEPROOF_RATE_LIMIT_PER_MINUTE": "100000000",
    }
    args = ["-m", "uvicorn", "traceproof_api.main:create_app", "--factory", "--port", str(port)]
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, *args, "--log-level", "error"], env=env
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(200):
            try:
                httpx.get(f"{url}/health/ready", timeout=2)
                break
            except httpx.TransportError:
                time.sleep(0.1)
        # On Windows the interpreter of a virtual environment starts the real one as a child.
        own = psutil.Process(process.pid)
        yield url, max([own, *own.children(recursive=True)], key=lambda p: p.memory_info().rss)
    finally:
        for child in psutil.Process(process.pid).children(recursive=True):
            child.terminate()
        process.terminate()
        process.wait(10)


def sample_traces() -> list[dict[str, Any]]:
    """Real traces of the demo applications, with 3 to 8 spans each."""
    recorder = Recorder(random.Random(5))  # noqa: S311
    before = runtime.tracer()
    with recorder.recording():
        for case in benchmark_cases():
            target(case)
    recorder.close()
    runtime.use_tracer(before)
    return list(recorder.traces.values())


def fresh(trace: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """A copy with a new id, at a random time in the past week."""
    start = datetime.now(UTC) - timedelta(seconds=rng.uniform(60, 7 * 86_400))
    spans = [
        s
        | {"started_at": start.isoformat(), "ended_at": (start + timedelta(seconds=1)).isoformat()}
        for s in trace["spans"]
    ]
    return trace | {"id": uuid.uuid4().hex, "spans": spans}


def ingest(http: httpx.Client, traces: list[dict[str, Any]], seconds: float) -> None:
    spans = statistics.mean(len(t["spans"]) for t in traces)
    for name, size in (("one trace per request", 1), ("50 traces per request", 50)):
        deadline = time.perf_counter() + seconds

        def send(seed: int, size: int = size, deadline: float = deadline) -> list[float]:
            rng, took = random.Random(seed), []  # noqa: S311
            while time.perf_counter() < deadline:
                batch = [fresh(rng.choice(traces), rng) for _ in range(size)]
                path, body = (
                    ("/traces", batch[0]) if size == 1 else ("/traces/batch", {"traces": batch})
                )
                started = time.perf_counter()
                http.post(path, json=body).raise_for_status()
                took.append((time.perf_counter() - started) * 1000)
            return took

        started = time.perf_counter()
        with ThreadPoolExecutor(CLIENTS) as pool:
            took = [ms for part in pool.map(send, range(CLIENTS)) for ms in part]
        elapsed = time.perf_counter() - started
        rate = len(took) * size / elapsed
        record("ingestion", name, traces_per_s=rate, spans_per_s=rate * spans, **spread(took))


def reads(http: httpx.Client, project: str) -> None:
    trace = http.get("/traces", params={"project_id": project, "limit": 1}).json()["items"][0]["id"]
    start = (datetime.now(UTC) - timedelta(days=7)).isoformat()
    query = {"project_id": project, "start": start}
    calls = {
        "list 50 traces": ("/traces", query | {"limit": 50}),
        "search traces by name": ("/traces", query | {"q": "agent", "limit": 50}),
        "one trace with spans": (f"/traces/{trace}", {}),
        "overview figures, 7 days": ("/analytics/overview", query),
        "latency page, 7 days": ("/analytics/latency", query),
    }
    for name, (path, params) in calls.items():

        def get(path: str = path, params: dict[str, Any] = params) -> None:
            http.get(path, params=params).raise_for_status()

        get()
        record("api", name, **spread(timed(get, 100)))
    with ThreadPoolExecutor(CLIENTS) as pool:
        path, params = calls["list 50 traces"]
        started = time.perf_counter()
        took = [
            ms
            for part in pool.map(
                lambda _: timed(lambda: http.get(path, params=params), 40), range(CLIENTS)
            )
            for ms in part
        ]
        rate = len(took) / (time.perf_counter() - started)
    record("api", f"list 50 traces, {CLIENTS} clients", requests_per_s=rate, **spread(took))


def queries(database_url: str, project: str) -> None:
    statements = {
        "newest 50 traces": "SELECT * FROM traces WHERE project_id = :p ORDER BY started_at DESC, id DESC LIMIT 50",
        "spans of one trace": "SELECT * FROM spans WHERE project_id = :p AND trace_id = (SELECT id FROM traces WHERE project_id = :p LIMIT 1)",
        "P95 latency over 7 days": "SELECT percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms) FROM traces WHERE project_id = :p AND started_at > now() - interval '7 days'",
    }  # fmt: skip
    engine = create_engine(database_url)
    with engine.connect() as db:
        db.execute(text("ANALYZE"))
        for name, sql in statements.items():
            record(
                "database",
                name,
                **spread(timed(lambda q=sql: db.execute(text(q), {"p": project}).all(), 100)),
            )
        for table in ("traces", "spans"):
            record(
                "database",
                f"rows in {table}",
                rows=float(db.scalar(text(f"SELECT count(*) FROM {table}")) or 0),  # noqa: S608
            )
    engine.dispose()


# --- Evaluation --------------------------------------------------------------------------


def evaluation(http: httpx.Client, database_url: str, project: str) -> None:
    cases = benchmark_cases()
    outputs = {c.id: call_target(target, c) for c in cases}
    checks = [create(name, {}, resources_from_environment()) for name in EVALUATORS]
    took = timed(lambda: [evaluate_output(c, outputs[c.id], checks) for c in cases], 20)
    record(
        "evaluation",
        "12 rule-based evaluators, in memory",
        cases_per_s=100_000 / statistics.median(took),
    )

    def post(path: str, body: Any) -> Any:
        response = http.post(path, json=body)
        response.raise_for_status()
        return response.json()

    def dataset(name: str, rows: list[Any]) -> str:
        body = {"project_id": project, "name": name, "examples": rows}
        return str(post("/datasets", body)["versions"][0]["id"])

    engine = create_engine(database_url, pool_size=20)
    sessions = sessionmaker(engine, expire_on_commit=False)

    def run(name: str, body: dict[str, Any], given: Any, concurrency: int, resources: Any) -> float:
        body = body | {"project_id": project, "name": name}
        experiment = post("/experiments", body)["id"]
        job = post(f"/experiments/{experiment}/run", {"outputs": given})["id"]
        started = time.perf_counter()
        verdict = execute_job(
            sessions,
            uuid.UUID(job),
            resources,
            concurrency=concurrency,
            default_provider_limit=concurrency,
        )
        elapsed = time.perf_counter() - started
        if verdict != "done":
            raise RuntimeError(f"The job ended as {verdict}")
        return elapsed

    version = dataset("benchmark", [c.model_dump(mode="json") for c in cases])
    given = {
        k: v.model_dump(mode="json", exclude={"trace_id", "error"}) for k, v in outputs.items()
    }
    body = {
        "dataset_version_id": version,
        "target": {"kind": "recorded"},
        "evaluators": [{"name": n} for n in EVALUATORS],
    }
    for concurrency in (1, 8):
        elapsed = run(
            f"recorded {concurrency}", body, given, concurrency, resources_from_environment
        )
        record(
            "evaluation",
            f"worker job, 100 recorded outputs, {concurrency} at once",
            seconds=elapsed,
            cases_per_s=100 / elapsed,
        )

    model = extractive_model()

    def slow(request: CompletionRequest) -> Completion:
        time.sleep(MODEL_WAIT)
        return model.complete(request)

    base = resources_from_environment()
    waiting = type(base)(
        chat=base.chat,
        embedding=base.embedding,
        price=base.price,
        generator=lambda _: ScriptedProvider(slow),
    )
    asked = [with_documents(c) for c in cases if c.context["app"] == "support"][:24]
    prompt = post(
        "/prompts", {"project_id": project, "name": "p", "content": support.PROMPTS["v1"]}
    )
    body = {
        "dataset_version_id": dataset("support", asked),
        "prompt_version_id": prompt["latest"]["id"],
        "target": {
            "kind": "llm",
            "provider": "offline",
            "model": "extractive",
            "refusal_marker": "do not know",
        },
        "evaluators": [{"name": "contains"}, {"name": "refusal"}],
    }
    for concurrency in (1, 4, 8):
        elapsed = run(f"llm {concurrency}", body, None, concurrency, lambda _: waiting)
        record(
            "evaluation",
            f"worker job, 24 model calls of {MODEL_WAIT * 1000:.0f} ms (simulated), {concurrency} at once",
            seconds=elapsed,
        )
    engine.dispose()

    asked_cases = [c for c in cases if c.context["app"] == "support"]
    for name, call in (("v1", support.target), ("v2, planted regression", support.target_v2)):
        runs = [evaluate_output(c, call_target(call, c), checks) for c in asked_cases]
        refused = [
            r.score
            for c in runs
            for r in c.results
            if r.evaluator == "refusal" and r.score is not None
        ]
        record(
            "prompts",
            f"support prompt {name}",
            cases=len(runs),
            passed=sum(c.passed is True for c in runs),
            mean_refusal_score=statistics.mean(refused),
        )


def retrieval() -> None:
    questions = [c.query for c in benchmark_cases() if c.context["app"] == "complaints"]
    for name, cached in (("query vectors cached", True), ("not cached", False)):
        index = Index(complaints.complaints(), cache_queries=cached)
        for question in questions:
            index.search(question, "hybrid", 4)
        took = timed(lambda i=index: [i.search(q, "hybrid", 4) for q in questions], 30)
        record(
            "retrieval",
            f"hybrid search, {name}",
            us_per_query=statistics.median(took) * 1000 / len(questions),
            chunks=len(index.chunks),
        )


# --- Report ------------------------------------------------------------------------------


def environment(database_url: str) -> dict[str, Any]:
    engine = create_engine(database_url)
    with engine.connect() as db:
        postgres = str(db.scalar(text("SHOW server_version")))
    engine.dispose()
    return {
        "date": datetime.now(UTC).date().isoformat(),
        "os": platform.platform(),
        "cpu": platform.processor(),
        "cores": psutil.cpu_count(logical=False),
        "threads": psutil.cpu_count(),
        "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
        "cpu_load_before_percent": psutil.cpu_percent(interval=1),
        "python": platform.python_version(),
        "postgresql": postgres,
    }


def markdown(report: dict[str, Any]) -> str:
    lines = [f"- {key.replace('_', ' ')}: {value}" for key, value in report["environment"].items()]
    for section, rows in report["results"].items():
        lines += ["", f"### {section.capitalize()}", "", "| Case | Result |", "|---|---|"]
        for name, numbers in rows.items():
            shown = ", ".join(f"{k.replace('_', ' ')} {v:,g}" for k, v in numbers.items())
            lines.append(f"| {name} | {shown} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=6, help="length of each ingestion test")
    args = parser.parse_args()
    configure_logging("WARNING")
    admin_url = normalize_url(os.environ["BENCH_DATABASE_URL"])
    name = f"traceproof_bench_{uuid.uuid4().hex[:12]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as db:
        db.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        about = environment(url)
        sdk()
        retrieval()
        traces = sample_traces()
        with server(url) as (address, process):
            with httpx.Client(base_url=f"{address}/api/v1", timeout=60) as http:
                body = {"email": "bench@example.com", "name": "Bench", "password": uuid.uuid4().hex}
                token = http.post("/auth/register", json=body).json()["access_token"]
                http.headers["Authorization"] = f"Bearer {token}"
                workspace = http.get("/workspaces").json()[0]["id"]
                project = http.post(
                    "/projects", json={"workspace_id": workspace, "name": "b"}
                ).json()["id"]
                record("memory", "API process at rest", mb=process.memory_info().rss / 2**20)
                http.params = {"project_id": project}
                ingest(http, traces, args.seconds)
                record(
                    "memory", "API process after ingestion", mb=process.memory_info().rss / 2**20
                )
                http.params = {}
                queries(url, project)
                reads(http, project)
                evaluation(http, url, project)
    finally:
        with admin.connect() as db:
            db.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()
    report = {"environment": about, "results": results}
    args.out.write_text(json.dumps(report, indent=2), "utf-8")
    args.out.with_suffix(".md").write_text(markdown(report), "utf-8")


if __name__ == "__main__":
    main()
