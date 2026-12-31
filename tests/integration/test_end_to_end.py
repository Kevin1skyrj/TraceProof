"""SDK, HTTP server, broker, Celery worker and CLI together.

The API runs in uvicorn on a real port and the worker is a real Celery worker. Only Redis is
replaced: fakeredis serves its protocol over TCP.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from api_client import Account, settings
from celery.contrib.testing.worker import start_worker
from fakeredis import TcpFakeServer
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update

from traceproof import TraceProof
from traceproof_api.main import create_app
from traceproof_cli.main import main
from traceproof_database import models as m
from traceproof_examples import runtime
from traceproof_examples import seed as seeding
from traceproof_worker import app as worker
from traceproof_worker.config import LocalSettings
from traceproof_worker.local import LocalSlots, run_once

pytestmark = pytest.mark.integration
CASES = [
    {"id": "a", "query": "one", "expected": {"answer": "1"}, "provenance": "synthetic"},
    {"id": "b", "query": "two", "expected": {"answer": "2"}, "provenance": "synthetic"},
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def redis_url() -> Iterator[str]:
    server = TcpFakeServer(("127.0.0.1", free_port()), server_type="redis")
    # Clients keep connections open, and closing must not wait for them.
    server.daemon_threads, server.block_on_close = True, False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"redis://127.0.0.1:{server.server_address[1]}/0"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def endpoint(database_url: str, engine: Engine, redis_url: str) -> Iterator[str]:
    port = free_port()
    config = uvicorn.Config(
        create_app(settings(database_url, redis_url=redis_url)), port=port, log_config=None
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        assert time.monotonic() < deadline, "the server did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(10)


@pytest.fixture(scope="module")
def celery_worker(database_url: str, engine: Engine, redis_url: str) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as env:
        env.setenv("TRACEPROOF_DATABASE_URL", database_url)
        env.setenv("TRACEPROOF_REDIS_URL", redis_url)
        for cached in (worker.get_settings, worker.sessions, worker.slots):
            cached.cache_clear()
        with start_worker(worker.app, pool="threads", perform_ping_check=False):
            yield
        worker.sessions().kw["bind"].dispose()


@pytest.fixture
def owner(endpoint: str) -> Iterator[Account]:
    with httpx.Client(base_url=endpoint, timeout=30) as http:
        yield Account(http, f"{uuid.uuid4().hex}@example.com")


def written(path: Path, text: str) -> str:
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_a_traced_application_is_gated_from_the_command_line(
    endpoint: str,
    celery_worker: None,
    owner: Account,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    key = owner.key["Authorization"].removeprefix("Bearer ")
    monkeypatch.setenv("TRACEPROOF_ENDPOINT", endpoint)
    monkeypatch.setenv("TRACEPROOF_API_KEY", key)

    def printed(label: str) -> str:
        lines = capsys.readouterr().out.splitlines()
        return next(line.split(": ", 1)[1] for line in lines if line.startswith(label))

    data = written(tmp_path / "numbers.jsonl", "\n".join(map(json.dumps, CASES)))
    assert main(["datasets", "import", data]) == 0
    version = printed("dataset version id")
    assert main(["datasets", "import", data]) == 0
    assert printed("dataset version id") == version, "unchanged content is not a new version"

    body: dict[str, Any] = {
        "name": "numbers",
        "dataset_version_id": version,
        "target": {"kind": "recorded"},
        "evaluators": [{"name": "exact_match"}],
    }
    experiment = owner.post("/experiments", body, owner.key).json()["id"]

    # The application under test traces itself and returns the trace's id.
    with TraceProof(api_key=key, project="demo", base_url=endpoint) as client:
        outputs = []
        for case, answer in zip(CASES, "12", strict=True):
            with client.trace("application") as span:
                span.set_output(answer)
                outputs.append({"id": case["id"], "output": answer, "trace_id": span.trace_id})
        client.flush()
    good = written(tmp_path / "good.jsonl", "\n".join(map(json.dumps, outputs)))
    bad = written(tmp_path / "app.py", "def answer(example):\n    return '1'\n")
    gates = written(
        tmp_path / "gates.yaml",
        "evaluation:\n  dataset: numbers\n  thresholds:\n    max_regressions: 0\n",
    )

    run = ["experiments", "run", experiment, "--timeout", "30"]
    assert main([*run, "--outputs", good]) == 0
    baseline = printed("run id")
    compared = [*run, "--baseline", baseline, "--config", gates]
    assert main([*compared, "--target", f"{bad}:answer"]) == 1
    assert "1 regression" in capsys.readouterr().out
    assert main([*compared, "--outputs", good]) == 0

    traces = owner.get("/traces", project_id=owner.project).json()["items"]
    linked = owner.get(f"/traces/{traces[0]['id']}/evaluations").json()
    assert {e["outcome"] for e in linked} == {"PASSED"}

    reports = owner.get("/regression-reports", project_id=owner.project).json()["items"]
    failed = next(r for r in reports if not r["passed"])
    again = owner.get(f"/regression-reports/{failed['id']}").json()
    assert again["counts"]["regression"] == 1
    for kind, start in (("json", "{"), ("html", "<!"), ("junit", "<?xml"), ("markdown", "#")):
        shown = owner.get(f"/regression-reports/{failed['id']}/download", format=kind)
        assert shown.text.lstrip().startswith(start)
        assert "attachment" in shown.headers["content-disposition"]


def test_server_problems_exit_with_bad_input(
    endpoint: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("TRACEPROOF_API_KEY", raising=False)
    monkeypatch.setenv("TRACEPROOF_ENDPOINT", endpoint)
    run = ["experiments", "run", str(uuid.uuid4())]
    assert main(run) == 2
    assert "TRACEPROOF_API_KEY" in capsys.readouterr().err
    monkeypatch.setenv("TRACEPROOF_API_KEY", "tp_wrong")
    assert main(run) == 2
    assert "Invalid API key" in capsys.readouterr().err
    monkeypatch.setenv("TRACEPROOF_ENDPOINT", f"http://127.0.0.1:{free_port()}")
    assert main(run) == 2


def test_a_job_whose_message_was_lost_is_found_and_run(
    endpoint: str, celery_worker: None, owner: Account, database_url: str, engine: Engine
) -> None:
    body = {"name": "d", "project_id": owner.project, "examples": CASES}
    version = owner.post("/datasets", body).json()["versions"][0]["id"]
    body = {
        "name": "e",
        "project_id": owner.project,
        "dataset_version_id": version,
        "target": {"kind": "recorded"},
        "evaluators": [{"name": "exact_match"}],
    }
    experiment = owner.post("/experiments", body).json()["id"]
    outputs = {"a": {"output": "1"}, "b": {"output": "2"}}
    # This API has no broker, so nothing tells the worker about the job.
    with TestClient(create_app(settings(database_url, redis_url=None))) as silent:
        path = f"/api/v1/experiments/{experiment}/run"
        job = silent.post(path, json={"outputs": outputs}, headers=owner.user).json()["id"]
    late = update(m.EvaluationJob).where(m.EvaluationJob.id == uuid.UUID(job))
    with engine.begin() as connection:
        connection.execute(late.values(created_at=datetime.now(UTC) - timedelta(minutes=5)))
    assert worker.requeue_stalled() >= 1
    deadline = time.monotonic() + 20
    while (shown := owner.get(f"/evaluations/{job}").json())["status"] != "COMPLETED":
        assert time.monotonic() < deadline, shown
        time.sleep(0.05)
    assert [r["outcome"] for r in shown["results"]] == ["PASSED", "PASSED"]


def test_the_local_worker_needs_no_broker(
    endpoint: str, owner: Account, database_url: str, engine: Engine
) -> None:
    body = {"name": "d", "project_id": owner.project, "examples": CASES}
    version = owner.post("/datasets", body).json()["versions"][0]["id"]
    body = {
        "name": "e",
        "project_id": owner.project,
        "dataset_version_id": version,
        "target": {"kind": "recorded"},
        "evaluators": [{"name": "exact_match"}],
    }
    experiment = owner.post("/experiments", body).json()["id"]
    outputs = {"a": {"output": "1"}, "b": {"output": "x"}}
    job = owner.post(f"/experiments/{experiment}/run", {"outputs": outputs}).json()
    config = LocalSettings(_env_file=None, database_url=database_url)
    due: Any = defaultdict(lambda: datetime.min.replace(tzinfo=UTC))
    deadline = time.monotonic() + 20
    # The Celery worker of the other test may take the job first, and either is fine.
    while (shown := owner.get(f"/evaluations/{job['id']}").json())["status"] != "COMPLETED":
        assert time.monotonic() < deadline, shown
        run_once(worker.create_sessions(config.database_url, 2), config, due, LocalSlots())
    assert [r["outcome"] for r in shown["results"]] == ["PASSED", "FAILED"]


def test_the_demo_data_shows_the_planted_regression(
    endpoint: str, celery_worker: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = runtime.tracer()
    api = seeding.Api(endpoint)
    api.sign_in(f"{uuid.uuid4().hex}@example.com", "a long demo password")
    try:
        project = seeding.seed(api, traces=12, days=2, wait=60)
        assert seeding.seed(api, traces=12, days=2, wait=60) == project, "created only once"
    finally:
        runtime.use_tracer(before)

    query = f"?project_id={project}&limit=100"
    listed = api("GET", f"/regression-reports{query}")["items"]
    reports = [api("GET", f"/regression-reports/{r['id']}") for r in listed]
    report = next(r for r in reports if "prompt v2" in r["comparison"]["candidate"]["name"])
    assert report["comparison"]["candidate"]["source"] == seeding.SOURCE
    assert not report["passed"]
    changes = report["comparison"]["cases"]
    lost = {c["example_id"] for c in changes if c["change"] == "regression"}
    assert lost and all(case.startswith("none-") for case in lost)
