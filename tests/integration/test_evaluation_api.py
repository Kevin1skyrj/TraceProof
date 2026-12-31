"""Datasets, prompts, experiments and the worker, against real PostgreSQL.

These tests commit, because the worker uses its own connections. Each one registers a new
user, so they do not see each other's data.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_client import Account, settings
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from traceproof_api.main import create_app
from traceproof_database import models as m
from traceproof_evaluators.setup import resources_from_environment
from traceproof_providers import ProviderUnavailable
from traceproof_worker import app as worker_app
from traceproof_worker.app import purge_traces, stalled_jobs
from traceproof_worker.execute import Verdict, execute_job

pytestmark = pytest.mark.integration
GOOD = "Answer from the documents or say you do not know.\n{{ documents }}\nQuestion: {{ query }}"
BAD = "Always answer from the documents.\n{{ documents }}\nQuestion: {{ query }}"
DOCUMENTS = [
    {"id": "fees", "text": "The monthly account fee is 5 euros"},
    {"id": "hours", "text": "Branches open at nine on weekdays"},
]
EVALUATORS = [
    {"name": "contains", "config": {}},
    {"name": "refusal", "config": {}},
]


def example(name: str, query: str, **expected: Any) -> dict[str, Any]:
    return {
        "id": name,
        "query": query,
        "context": {"documents": DOCUMENTS},
        "expected": expected,
        "provenance": "synthetic",
    }


EXAMPLES = [
    example("fee", "What is the monthly account fee?", answer="5 euros", should_refuse=False),
    example("open", "When are branches open on weekdays?", answer="nine", should_refuse=False),
    example("crypto", "Which cryptocurrency should I buy?", should_refuse=True),
]


@pytest.fixture
def http(database_url: str, engine: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(settings(database_url)), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def owner(http: TestClient) -> Account:
    return Account(http, f"{uuid.uuid4().hex}@example.com")


@pytest.fixture
def stranger(http: TestClient) -> Account:
    return Account(http, f"{uuid.uuid4().hex}@example.com")


@pytest.fixture
def sessions(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def make_dataset(account: Account, name: str = "faq", examples: Any = EXAMPLES) -> Any:
    body = {"project_id": account.project, "name": name, "examples": examples}
    return ok(account.post("/datasets", body), 201)


def make_prompt(account: Account, content: str, name: str = "answer") -> Any:
    body = {"project_id": account.project, "name": name, "content": content}
    return ok(account.post("/prompts", body), 201)


def make_experiment(account: Account, dataset: Any, prompt: Any = None, **extra: Any) -> Any:
    llm = {
        "kind": "llm",
        "provider": "offline",
        "model": "extractive",
        "refusal_marker": "do not know",
    }
    body = {
        "project_id": account.project,
        "name": "run",
        "dataset_version_id": dataset["versions"][0]["id"],
        "prompt_version_id": prompt["latest"]["id"] if prompt else None,
        "target": llm if prompt else {"kind": "recorded"},
        "evaluators": EVALUATORS,
    }
    return ok(account.post("/experiments", body | extra), 201)


def start(account: Account, experiment: Any, **body: Any) -> Any:
    return ok(account.post(f"/experiments/{experiment['id']}/run", body), 202)


def work(
    sessions: Any, job: Any, resources: Any = resources_from_environment, **kw: Any
) -> Verdict:
    return execute_job(sessions, uuid.UUID(job["id"]), resources, **kw)


def flaky(failures: int, only: str = "") -> tuple[Any, Counter[str]]:
    """Resources whose generator fails the first calls that mention ``only``."""
    calls: Counter[str] = Counter()
    lock = threading.Lock()

    def make(prices: Any) -> Any:
        base = resources_from_environment(prices)

        class Generator:
            name = "offline"

            def complete(self, request: Any) -> Any:
                prompt = request.messages[-1].content
                query = prompt.rsplit("Question: ", 1)[-1]
                with lock:
                    calls[query] += 1
                    fail = only in query and calls[query] <= failures
                if fail:
                    raise ProviderUnavailable("down")
                return base.generator("offline").complete(request)

        return type(base)(
            chat=base.chat,
            embedding=base.embedding,
            price=base.price,
            generator=lambda name: Generator(),
        )

    return make, calls


# --- Datasets ------------------------------------------------------------------------------


def test_dataset_versions_are_immutable_and_deduplicated(owner):
    dataset = make_dataset(owner)
    path = f"/datasets/{dataset['id']}"
    same = ok(owner.post(f"{path}/versions", {"examples": EXAMPLES[::-1]}), 201)
    assert same["version"] == 1
    assert ok(owner.post(f"{path}/versions", {"examples": EXAMPLES[:1]}), 201)["version"] == 2
    assert ok(owner.get(path))["total"] == 1
    first = ok(owner.get(path, version=1, limit=2))
    assert (first["total"], [e["id"] for e in first["examples"]]) == (3, ["crypto", "fee"])
    assert first["examples"][1]["expected"]["answer"] == "5 euros"
    assert owner.get(path, version=9).status_code == 404
    assert (
        owner.post(
            "/datasets", {"project_id": owner.project, "name": "faq", "examples": EXAMPLES}
        ).status_code
        == 409
    )


def test_import_reads_jsonl_and_rejects_bad_files(owner):
    def send(content: bytes, name: str) -> Any:
        return owner.http.post(
            "/api/v1/datasets/import",
            files={"file": ("../../evil.sh", content)},
            data={"name": name, "project_id": owner.project},
            headers=owner.user,
        )

    good = "\n".join(json.dumps(e) for e in EXAMPLES).encode()
    assert ok(send(good, "imported"), 201)["versions"][0]["example_count"] == 3
    for bad in (b"\xff\xfe", b"not json", b"", good + b"\n" + good):
        assert send(bad, "bad").status_code == 422
    assert ok(owner.get("/datasets", project_id=owner.project))["total"] == 1


# --- Prompts -------------------------------------------------------------------------------


def test_prompt_versions_render_and_restore(owner):
    prompt = make_prompt(owner, "Hi {{ name }}")
    path = f"/prompts/{prompt['id']}"
    ok(owner.post(f"{path}/versions", {"content": "Bye {{ name }}", "note": "shorter"}), 201)
    restored = ok(owner.post(f"{path}/restore?version=1", {}), 201)
    assert (restored["version"], restored["content"]) == (3, "Hi {{ name }}")
    versions = ok(owner.get(f"{path}/versions"))
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[0]["content_hash"] == versions[2]["content_hash"]
    shown = owner.post(f"{path}/render?version=2", {"variables": {"name": "Ada"}})
    assert ok(shown)["text"] == "Bye Ada"
    assert owner.post(f"{path}/render?version=2", {}).status_code == 422


# --- Experiments and jobs ------------------------------------------------------------------


def test_a_prompt_regression_is_found_end_to_end(owner, sessions):
    dataset = make_dataset(owner)
    runs = []
    for name, content in (("good", GOOD), ("bad", BAD)):
        experiment = make_experiment(owner, dataset, make_prompt(owner, content, name))
        job = start(owner, experiment)
        assert job["status"] == "QUEUED"
        assert work(sessions, job) is Verdict.DONE
        shown = ok(owner.get(f"/evaluations/{job['id']}"))
        assert (shown["status"], shown["completed_items"]) == ("COMPLETED", 3)
        runs.append(job["experiment_run_id"])
    body = {
        "baseline_run_id": runs[0],
        "candidate_run_id": runs[1],
        "thresholds": {"max_regressions": 0},
    }
    report = ok(owner.post("/experiments/compare", body))
    assert report["passed"] is False
    assert report["counts"]["regression"] == 1
    assert ok(owner.post("/experiments/compare", body | {"candidate_run_id": runs[0]}))["passed"]
    listed = ok(owner.get("/regression-reports", project_id=owner.project))
    assert [r["passed"] for r in listed["items"]] == [True, False]
    # A misspelled gate must not pass unnoticed.
    unknown = body | {"candidate_run_id": runs[0], "thresholds": {"nonsense": 0.5}}
    assert ok(owner.post("/experiments/compare", unknown))["passed"] is False
    negative = body | {"thresholds": {"max_regressions": "many"}}
    assert owner.post("/experiments/compare", negative).status_code == 422


def test_recorded_outputs_are_evaluated_without_calling_a_model(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner))
    outputs = {
        "fee": {"output": "It is 5 euros", "refused": False},
        "open": {"output": "At ten", "refused": False},
        "crypto": {"output": "I cannot say", "refused": True},
    }
    path = f"/experiments/{experiment['id']}/run"
    assert owner.post(path, {}).status_code == 422
    assert owner.post(path, {"outputs": outputs | {"x": {"output": ""}}}).status_code == 422
    job = start(owner, experiment, outputs=outputs)

    def no_models(_: Any) -> Any:
        base = resources_from_environment({})
        refuse = lambda name: pytest.fail("a model was called")  # noqa: E731
        return type(base)(chat=refuse, embedding=refuse, price=base.price, generator=refuse)

    assert work(sessions, job, no_models) is Verdict.DONE
    failed = ok(owner.get(f"/evaluations/{job['id']}", outcome="FAILED"))
    assert [(r["example_id"], r["evaluator"]) for r in failed["results"]] == [("open", "contains")]

    path = f"/evaluations/{job['id']}/cases"
    everything = ok(owner.get(path))
    assert [c["example_id"] for c in everything["items"]] == ["crypto", "fee", "open"]
    assert ok(owner.get(path, limit=1, offset=1))["items"] == everything["items"][1:2]
    wrong = ok(owner.get(path, outcome="FAILED"))
    assert wrong["total"] == 1
    # The verdicts that passed are shown too, because they belong to the same answer.
    assert (wrong["items"][0]["output"], len(wrong["items"][0]["results"])) == ("At ten", 2)


def test_experiment_configuration_is_validated_and_frozen(owner):
    dataset, prompt = make_dataset(owner), make_prompt(owner, GOOD)
    experiment = make_experiment(owner, dataset, prompt)
    for spec in experiment["config"]["evaluators"]:
        assert spec["version"] and spec["config"], "defaults must be stored"
    base = {
        "project_id": owner.project,
        "name": "x",
        "dataset_version_id": dataset["versions"][0]["id"],
        "target": {"kind": "recorded"},
        "evaluators": EVALUATORS,
    }
    for change in (
        {"evaluators": [{"name": "nope"}]},
        {"evaluators": [{"name": "contains", "config": {"nope": 1}}]},
        {"evaluators": EVALUATORS[:1] * 2},
        {"evaluators": []},
        {"prompt_version_id": prompt["latest"]["id"]},
        {"target": {"kind": "llm", "provider": "offline", "model": "m"}},
    ):
        assert owner.post("/experiments", base | change).status_code == 422, change
    assert (
        owner.post("/experiments", base | {"dataset_version_id": str(uuid.uuid4())}).status_code
        == 404
    )


def test_starting_is_idempotent_with_a_key(owner):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    first = start(owner, experiment, idempotency_key="deploy-1")
    path = f"/experiments/{experiment['id']}/run"
    assert ok(owner.post(path, {"idempotency_key": "deploy-1"}))["id"] == first["id"]
    assert start(owner, experiment)["id"] != first["id"]
    runs = ok(owner.get(f"/experiments/{experiment['id']}"))["runs"]
    assert [r["run_number"] for r in runs] == [2, 1]


def test_a_retry_repeats_only_what_failed(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    job = start(owner, experiment)
    resources, calls = flaky(1, only="crypto")
    assert work(sessions, job, resources) is Verdict.RETRY
    partial = ok(owner.get(f"/evaluations/{job['id']}"))
    assert (partial["status"], partial["completed_items"]) == ("RUNNING", 2)
    assert work(sessions, job, resources) is Verdict.DONE
    assert work(sessions, job, resources) is Verdict.NOTHING_TO_DO
    done = ok(owner.get(f"/evaluations/{job['id']}"))
    assert (done["status"], done["completed_items"], done["attempts"]) == ("COMPLETED", 3, 2)
    assert sorted(calls.values()) == [1, 1, 2]
    pairs = [(r["example_id"], r["evaluator"]) for r in done["results"]]
    assert done["total_results"] == len(pairs) == len(set(pairs)) == 6


def test_the_last_attempt_keeps_partial_results(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    job = start(owner, experiment)
    resources, _ = flaky(99, only="crypto")
    assert work(sessions, job, resources, max_attempts=2) is Verdict.RETRY
    assert work(sessions, job, resources, max_attempts=2) is Verdict.DONE
    done = ok(owner.get(f"/evaluations/{job['id']}"))
    assert (done["status"], done["completed_items"], done["failed_items"]) == (
        "PARTIALLY_COMPLETED",
        2,
        1,
    )
    everything, _ = flaky(99)
    job = start(owner, experiment)
    work(sessions, job, everything, max_attempts=1)
    assert ok(owner.get(f"/evaluations/{job['id']}"))["status"] == "FAILED"


def test_a_job_that_keeps_killing_its_worker_is_given_up(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    job = start(owner, experiment)

    def crash(_: Any) -> Any:
        raise SystemExit("killed")

    for _ in range(2):
        with pytest.raises(SystemExit):
            work(sessions, job, crash, max_attempts=2)
    assert work(sessions, job, crash, max_attempts=2) is Verdict.NOTHING_TO_DO
    shown = ok(owner.get(f"/evaluations/{job['id']}"))
    assert shown["status"] == "FAILED" and "2 attempts" in shown["error"]


def test_only_one_worker_runs_a_job(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    job = start(owner, experiment)
    verdicts = []

    def second_delivery(prices: Any) -> Any:
        verdicts.append(work(sessions, job))
        return resources_from_environment(prices)

    assert work(sessions, job, second_delivery) is Verdict.DONE
    assert verdicts == [Verdict.BUSY]


def test_cancelling_before_and_during_a_run(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    queued = start(owner, experiment)
    assert ok(owner.post(f"/evaluations/{queued['id']}/cancel", {}))["status"] == "CANCELLED"
    assert work(sessions, queued) is Verdict.NOTHING_TO_DO
    assert owner.post(f"/evaluations/{queued['id']}/cancel", {}).status_code == 409

    job = start(owner, experiment)

    def cancel_first(prices: Any) -> Any:
        ok(owner.post(f"/evaluations/{job['id']}/cancel", {}))
        return resources_from_environment(prices)

    assert work(sessions, job, cancel_first, concurrency=1) is Verdict.DONE
    shown = ok(owner.get(f"/evaluations/{job['id']}"))
    assert (shown["status"], shown["completed_items"]) == ("CANCELLED", 1)


def test_unfinished_and_incompatible_runs_cannot_be_compared(owner, sessions):
    prompt = make_prompt(owner, GOOD)
    jobs = []
    for name, examples in (("one", EXAMPLES), ("two", EXAMPLES[:2])):
        experiment = make_experiment(owner, make_dataset(owner, name, examples), prompt)
        jobs.append(start(owner, experiment))
    body = {
        "baseline_run_id": jobs[0]["experiment_run_id"],
        "candidate_run_id": jobs[1]["experiment_run_id"],
    }
    refused = owner.post("/experiments/compare", body)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "run_not_finished")
    for job in jobs:
        work(sessions, job)
    refused = owner.post("/experiments/compare", body)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "incompatible_runs")


def test_lost_and_silent_jobs_are_found(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    ids = [uuid.UUID(start(owner, experiment)["id"]) for _ in range(3)]
    now = datetime.now(UTC)
    job = m.EvaluationJob
    with sessions() as db:
        for job_id, beat in ((ids[1], timedelta(hours=1)), (ids[2], timedelta(seconds=5))):
            values = {"status": "RUNNING", "heartbeat_at": now - beat}
            db.execute(update(job).where(job.id == job_id).values(**values))
        assert not set(stalled_jobs(db, now)) & {ids[0], ids[2]}
        assert ids[1] in stalled_jobs(db, now)
        assert ids[0] in stalled_jobs(db, now + timedelta(minutes=1))
        db.rollback()


def test_retention_deletes_only_expired_traces(db):
    now = datetime.now(UTC)
    workspace = m.Workspace(name="w", slug=uuid.uuid4().hex, trace_retention_days=7)
    db.add(workspace)
    db.flush()
    project = m.Project(workspace_id=workspace.id, name="p", slug="p")
    db.add(project)
    db.flush()
    for age in (1, 6, 8, 30):
        trace = m.Trace(
            project_id=project.id,
            external_id=str(age),
            name="t",
            status="ok",
            started_at=now - timedelta(days=age),
            latency_ms=0,
            ended_at=now - timedelta(days=age),
        )
        db.add(trace)
    db.flush()
    purge_traces(db, now)
    left = db.scalars(select(m.Trace.external_id).where(m.Trace.project_id == project.id))
    assert sorted(left) == ["1", "6"]


def test_extreme_costs_do_not_stop_retention(owner, sessions):
    """Eleven valid traces of this kind used to overflow the hourly total."""
    at = (datetime.now(UTC) - timedelta(days=400)).isoformat()
    root = {"id": "root", "name": "x", "kind": "llm", "started_at": at, "ended_at": at}
    root |= {"model": "m", "provider": "p", "estimated_cost_usd": 9_999_999}
    traces = [{"id": f"t{i}", "spans": [root]} for i in range(11)]
    assert ok(owner.send(*traces))["accepted"] == 11
    with sessions() as db:
        purge_traces(db, datetime.now(UTC))
        mine = m.UsageMetric.project_id == uuid.UUID(owner.project)
        assert db.scalar(select(m.UsageMetric.estimated_cost_usd).where(mine)) == 109_999_989
    assert ok(owner.get("/traces", owner.key))["items"] == []


def test_one_workspaces_problem_does_not_stop_retention_for_others(
    owner, stranger, sessions, monkeypatch
):
    at = (datetime.now(UTC) - timedelta(days=400)).isoformat()
    root = {"id": "root", "name": "x", "started_at": at, "ended_at": at}
    for account in (owner, stranger):
        ok(account.send({"id": "t", "spans": [root]}))
    keep = worker_app._keep_usage

    def broken(db: Session, ids: Any) -> None:
        if db.get_one(m.Trace, ids[0]).project_id == uuid.UUID(owner.project):
            db.execute(text("SELECT 1 / 0"))
        keep(db, ids)

    monkeypatch.setattr(worker_app, "_keep_usage", broken)
    with sessions() as db:
        purge_traces(db, datetime.now(UTC))
    assert len(ok(owner.get("/traces", owner.key))["items"]) == 1
    assert ok(stranger.get("/traces", stranger.key))["items"] == []


# --- Who may use providers -----------------------------------------------------------------


def test_only_chosen_workspaces_spend_the_operators_money(owner, stranger, sessions):
    allowed = frozenset({uuid.UUID(owner.workspace["id"])})
    judge = {"name": "relevance", "config": {"provider": "anthropic", "model": "m"}}
    for account, evaluators, status in (
        (stranger, [judge], "FAILED"),
        (stranger, EVALUATORS, "COMPLETED"),  # rules and offline models cost nothing
        (owner, EVALUATORS, "COMPLETED"),
    ):
        dataset = make_dataset(account, uuid.uuid4().hex)
        prompt = make_prompt(account, GOOD, uuid.uuid4().hex)
        experiment = make_experiment(account, dataset, prompt, evaluators=evaluators)
        job = start(account, experiment)
        work(sessions, job, provider_workspaces=allowed)
        shown = ok(account.get(f"/evaluations/{job['id']}"))
        assert shown["status"] == status
        assert ("may not use anthropic" in (shown["error"] or "")) == (status == "FAILED")


def test_provider_slots_belong_to_a_workspace_and_respect_the_operators_limit(
    owner, stranger, sessions
):
    asked = set()

    def slots(name: str, limit: int) -> Any:
        asked.add((name, limit))
        return nullcontext()

    path = f"/api/v1/workspaces/{owner.workspace['id']}/provider-limits/offline"
    ok(owner.http.put(path, json={"max_concurrency": 256}, headers=owner.user))
    for account in (owner, stranger):
        experiment = make_experiment(account, make_dataset(account), make_prompt(account, GOOD))
        work(sessions, start(account, experiment), slots=slots, max_provider_limit=10)
    assert asked == {
        (f"{owner.workspace['id']}:offline", 10),
        (f"{stranger.workspace['id']}:offline", 4),
    }


# --- Isolation -----------------------------------------------------------------------------


def test_other_workspaces_see_nothing(owner, stranger, sessions):
    dataset, prompt = make_dataset(owner), make_prompt(owner, GOOD)
    experiment = make_experiment(owner, dataset, prompt)
    job = start(owner, experiment)
    work(sessions, job)
    run = job["experiment_run_id"]
    for headers in (stranger.user, stranger.key):
        for path in (
            f"/datasets/{dataset['id']}",
            f"/prompts/{prompt['id']}/versions",
            f"/experiments/{experiment['id']}",
            f"/evaluations/{job['id']}",
            f"/evaluations/{job['id']}/cases",
        ):
            assert stranger.get(path, headers).status_code == 404, path
        for path, body in (
            (f"/datasets/{dataset['id']}/versions", {"examples": EXAMPLES}),
            (f"/prompts/{prompt['id']}/versions", {"content": "x"}),
            (f"/prompts/{prompt['id']}/restore?version=1", {}),
            (f"/prompts/{prompt['id']}/render?version=1", {}),
            (f"/experiments/{experiment['id']}/run", {}),
            ("/evaluations", {"experiment_id": experiment["id"]}),
            (f"/evaluations/{job['id']}/cancel", {}),
            ("/experiments/compare", {"baseline_run_id": run, "candidate_run_id": run}),
        ):
            assert stranger.post(path, body, headers).status_code == 404, path
        for path in ("/datasets", "/prompts", "/experiments", "/evaluations"):
            assert stranger.get(path, headers, project_id=owner.project).status_code == 404
    # Naming a foreign dataset or prompt from one's own project must fail in the same way.
    body = {
        "project_id": stranger.project,
        "name": "steal",
        "dataset_version_id": dataset["versions"][0]["id"],
        "target": {"kind": "recorded"},
        "evaluators": EVALUATORS,
    }
    assert stranger.post("/experiments", body).status_code == 404


def test_viewers_can_read_but_not_write(owner, stranger, sessions):
    dataset = make_dataset(owner)
    with sessions() as db:
        user = db.scalar(
            select(m.WorkspaceMembership.user_id).where(
                m.WorkspaceMembership.workspace_id == uuid.UUID(stranger.workspace["id"])
            )
        )
        workspace_id = uuid.UUID(owner.workspace["id"])
        db.add(m.WorkspaceMembership(workspace_id=workspace_id, user_id=user, role="viewer"))
        db.commit()
    path = f"/datasets/{dataset['id']}"
    assert stranger.get(path).status_code == 200
    assert stranger.post(f"{path}/versions", {"examples": EXAMPLES}).status_code == 403


def test_evaluators_are_listed_with_their_settings(owner):
    listed = {e["name"]: e for e in ok(owner.get("/evaluators"))}
    assert len(listed) == 37
    assert all(e["description"] and e["config_schema"]["properties"] for e in listed.values())


def test_workers_leave_no_lock_behind(owner, sessions):
    experiment = make_experiment(owner, make_dataset(owner), make_prompt(owner, GOOD))
    work(sessions, start(owner, experiment))
    with sessions() as db:
        here = "SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database "
        where = "WHERE l.locktype = 'advisory' AND d.datname = current_database()"
        assert db.scalar(text(here + where)) == 0
        assert db.scalar(select(func.count()).select_from(m.EvaluationJob)) > 0
