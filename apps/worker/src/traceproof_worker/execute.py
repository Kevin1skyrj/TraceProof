"""Executes one evaluation job. Independent of Celery, so it can be tested directly.

Guarantees:

* One executor per job. A PostgreSQL advisory lock is held for the whole run and is released
  by the server if the process dies.
* Safe to run again. Finished examples are skipped, and unique keys reject duplicates.
* No repeated generation. An output is committed before it is evaluated, so a judge outage
  never pays for the same answer twice.
"""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from traceproof_core.evaluation import JobStatus, Outcome, RetrievedDocument
from traceproof_core.experiments import ExperimentConfig, LlmTarget
from traceproof_core.gates import Price
from traceproof_core.prompts import render
from traceproof_database import models as m
from traceproof_database.evaluation_store import (
    examples_of,
    output_values,
    save_output,
    save_results,
    to_example,
)
from traceproof_evaluators.base import Evaluator, Resources
from traceproof_evaluators.registry import create
from traceproof_evaluators.runner import TargetOutput, evaluate_output
from traceproof_providers import (
    CompletionRequest,
    InvalidResponse,
    Message,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
)
from traceproof_worker.limits import SlotTimeout

log = structlog.get_logger()
# Failures that a later attempt may not repeat, by the name stored with the result.
TRANSIENT = frozenset(
    kind.__name__
    for kind in (ProviderUnavailable, ProviderTimeout, RateLimited, InvalidResponse, SlotTimeout)
)
_CITATION = re.compile(r"\[([^\[\]]+)\]")

SlotFactory = Callable[[str, int], AbstractContextManager[None]]
ResourceFactory = Callable[[dict[str, Price]], Resources]


class Verdict(StrEnum):
    DONE = "done"
    RETRY = "retry"
    BUSY = "busy"
    NOTHING_TO_DO = "nothing_to_do"


@dataclass(frozen=True)
class Plan:
    """Everything the threads read. Loaded once, detached from any session."""

    job_id: uuid.UUID
    workspace_id: uuid.UUID
    run: m.ExperimentRun
    config: ExperimentConfig
    prompt: str | None
    examples: list[m.DatasetExample]
    prices: dict[str, Price]
    limits: dict[str, int]
    last_attempt: bool


def no_limit(provider: str, limit: int) -> AbstractContextManager[None]:
    return nullcontext()


def execute_job(
    sessions: sessionmaker[Session],
    job_id: uuid.UUID,
    make_resources: ResourceFactory,
    *,
    slots: SlotFactory = no_limit,
    concurrency: int = 8,
    max_attempts: int = 4,
    default_provider_limit: int = 4,
    max_provider_limit: int = 32,
    provider_workspaces: frozenset[uuid.UUID] | None = None,
) -> Verdict:
    lock_id = job_id.int & 0x7FFF_FFFF_FFFF_FFFF
    with sessions() as guard:
        # Session-level, on a connection used for nothing else, so commits do not release it.
        connection = guard.connection()
        if not connection.scalar(select(func.pg_try_advisory_lock(lock_id))):
            return Verdict.BUSY
        connection.commit()
        try:
            with sessions() as db:
                plan = _start(db, job_id, max_attempts)
            if plan is None:
                return Verdict.NOTHING_TO_DO
            try:
                if provider_workspaces is not None and plan.workspace_id not in provider_workspaces:
                    _refuse_hosted_providers(plan.config)
                resources = _limited(
                    make_resources(plan.prices),
                    plan,
                    slots,
                    default_provider_limit,
                    max_provider_limit,
                )
                evaluators = _rebuild(plan.config, resources)
            except ValueError as exc:
                # Configuration problems cannot improve with a retry.
                _finish(sessions, job_id, JobStatus.FAILED, str(exc))
                return Verdict.DONE
            return _run(sessions, plan, resources, evaluators, concurrency)
        finally:
            connection.scalar(select(func.pg_advisory_unlock(lock_id)))
            connection.commit()


def _start(db: Session, job_id: uuid.UUID, max_attempts: int) -> Plan | None:
    job = db.scalar(select(m.EvaluationJob).where(m.EvaluationJob.id == job_id).with_for_update())
    if job is None or JobStatus(job.status).is_terminal:
        return None
    now = datetime.now(UTC)
    if job.cancel_requested:
        job.status, job.finished_at = JobStatus.CANCELLED.value, now
        db.commit()
        return None
    if job.attempts >= max_attempts:
        # The last attempt always settles the job, so reaching this means it killed its worker.
        # Stop here: trying forever would take down one worker after another.
        job.status, job.finished_at = JobStatus.FAILED.value, now
        job.error = f"Stopped after {job.attempts} attempts: the worker died each time"
        db.commit()
        log.error("job_dead_lettered", job_id=str(job_id), attempts=job.attempts)
        return None
    job.status, job.heartbeat_at = JobStatus.RUNNING.value, now
    job.started_at = job.started_at or now
    job.attempts += 1
    last = job.attempts >= max_attempts
    db.commit()

    run = db.get_one(m.ExperimentRun, job.experiment_run_id)
    experiment = db.get_one(m.Experiment, run.experiment_id)
    prompt = (
        db.get_one(m.PromptVersion, experiment.prompt_version_id).content
        if experiment.prompt_version_id
        else None
    )
    workspace_id = db.get_one(m.Project, run.project_id).workspace_id
    done = select(m.EvaluationResultRow.example_id).where(
        m.EvaluationResultRow.experiment_run_id == run.id
    )
    finished = set(db.scalars(done.distinct()))
    prices = {
        f"{model.provider}/{model.name}": Price(
            input=model.input_usd_per_million, output=model.output_usd_per_million
        )
        for model in db.scalars(select(m.Model).where(m.Model.workspace_id == workspace_id))
        if model.input_usd_per_million is not None
    }
    limits = {
        row.provider: row.max_concurrency
        for row in db.scalars(
            select(m.ProviderConfig).where(m.ProviderConfig.workspace_id == workspace_id)
        )
    }
    examples = [e for e in examples_of(db, experiment.dataset_version_id) if e.id not in finished]
    plan = Plan(
        job_id=job_id,
        workspace_id=workspace_id,
        run=run,
        config=ExperimentConfig.model_validate(experiment.config),
        prompt=prompt,
        examples=examples,
        prices=prices,
        limits=limits,
        last_attempt=last,
    )
    db.expunge_all()
    return plan


class _Limited:
    """Holds a provider slot around each call, and only while the call is running."""

    def __init__(self, provider: Any, slot: Callable[[], AbstractContextManager[None]]) -> None:
        self.name = provider.name
        self._provider = provider
        self._slot = slot

    def complete(self, request: CompletionRequest) -> Any:
        with self._slot():
            return self._provider.complete(request)

    def embed(self, model: str, texts: list[str]) -> Any:
        with self._slot():
            return self._provider.embed(model, texts)


def _refuse_hosted_providers(config: ExperimentConfig) -> None:
    """For workspaces that may not spend the operator's money."""
    used = [spec.config.get("provider") for spec in config.evaluators]
    if isinstance(config.target, LlmTarget):
        used.append(config.target.provider)
    if hosted := sorted({name for name in used if name and name != "offline"}):
        raise ValueError(
            f"This workspace may not use {', '.join(hosted)}. The operator of this server "
            "decides who can, with TRACEPROOF_PROVIDER_WORKSPACES."
        )


def _limited(
    resources: Resources, plan: Plan, slots: SlotFactory, default: int, most: int
) -> Resources:
    def wrap(factory: Callable[[str], Any]) -> Callable[[str], Any]:
        def build(name: str) -> Any:
            limit = min(plan.limits.get(name, default), most)
            # Counted for each workspace, so that a busy one cannot block the others.
            return _Limited(factory(name), lambda: slots(f"{plan.workspace_id}:{name}", limit))

        return build

    return Resources(
        chat=wrap(resources.chat),
        embedding=wrap(resources.embedding),
        price=resources.price,
        generator=wrap(resources.generator or resources.chat),
    )


def _rebuild(config: ExperimentConfig, resources: Resources) -> list[Evaluator]:
    evaluators = []
    for spec in config.evaluators:
        evaluator = create(spec.name, spec.config, resources)
        if evaluator.version != spec.version:
            raise ValueError(
                f"{spec.name} is now version {evaluator.version}, but this experiment was "
                f"created with version {spec.version}. Create a new experiment."
            )
        evaluators.append(evaluator)
    return evaluators


def _run(
    sessions: sessionmaker[Session],
    plan: Plan,
    resources: Resources,
    evaluators: list[Evaluator],
    concurrency: int,
) -> Verdict:
    cancelled = threading.Event()

    def work(row: m.DatasetExample) -> bool:
        """Returns False when the example should be tried again later."""
        if cancelled.is_set():
            return True
        settled, cancel = _process(sessions, plan, resources, evaluators, row)
        if cancel:
            cancelled.set()
        return settled

    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="evaluate") as pool:
        settled = list(pool.map(work, plan.examples))
    if cancelled.is_set():
        _finish(sessions, plan.job_id, JobStatus.CANCELLED)
        return Verdict.DONE
    if not all(settled):
        log.info("job_needs_retry", job_id=str(plan.job_id), examples=settled.count(False))
        return Verdict.RETRY
    _finish(sessions, plan.job_id)
    return Verdict.DONE


def _process(
    sessions: sessionmaker[Session],
    plan: Plan,
    resources: Resources,
    evaluators: list[Evaluator],
    row: m.DatasetExample,
) -> tuple[bool, bool]:
    example = to_example(row)
    where = (
        m.RunOutput.experiment_run_id == plan.run.id,
        m.RunOutput.example_id == row.id,
    )
    with sessions() as db:
        saved = db.scalar(select(m.RunOutput).where(*where))
        output = TargetOutput.model_validate(output_values(saved)) if saved else None
    if output is None:
        output = _generate(plan, resources, example.query, example.context)
        if output.error in TRANSIENT and not plan.last_attempt:
            return False, _touch(sessions, plan.job_id)
        with sessions() as db:
            save_output(db, plan.run, row.id, output.model_dump(mode="json"))
            db.commit()
    case = evaluate_output(example, output, evaluators)
    if any(r.error in TRANSIENT for r in case.results) and not plan.last_attempt:
        return False, _touch(sessions, plan.job_id)
    failed = output.error is not None or any(r.outcome is Outcome.ERROR for r in case.results)
    with sessions() as db:
        # Results and progress commit together, so the counters always match the rows.
        stored = save_results(db, plan.run, row.id, case.results, output.trace_id)
        cancel = _progress(db, plan.job_id, failed if stored else None)
        db.commit()
    return True, cancel


def _generate(
    plan: Plan, resources: Resources, query: str, context: dict[str, Any]
) -> TargetOutput:
    target = plan.config.target
    if not isinstance(target, LlmTarget) or plan.prompt is None:
        return TargetOutput(output="", error="MissingOutput")
    documents = [RetrievedDocument.model_validate(d) for d in context.get("documents", [])]
    listed = "\n".join(f"[{d.id}] {' '.join(d.text.split())}" for d in documents)
    try:
        prompt = render(plan.prompt, {**context, "query": query, "documents": listed})
        generator = (resources.generator or resources.chat)(target.provider)
        completion = generator.complete(
            CompletionRequest(
                model=target.model,
                messages=[Message(role="user", content=prompt)],
                temperature=target.temperature,
                max_output_tokens=target.max_output_tokens,
            )
        )
    except Exception as exc:
        log.warning("generation_failed", job_id=str(plan.job_id), error=type(exc).__name__)
        return TargetOutput(output="", error=type(exc).__name__)
    refused: bool | None = completion.finish == "refusal" or None
    if target.refusal_marker and not refused:
        refused = target.refusal_marker.casefold() in completion.text.casefold()
    known = {d.id for d in documents}
    cited = [c for c in dict.fromkeys(_CITATION.findall(completion.text)) if c in known]
    return TargetOutput(
        output=completion.text,
        citations=cited,
        retrieved=documents if "documents" in context else None,
        refused=refused,
        latency_ms=completion.latency_ms,
        input_tokens=completion.usage.input_tokens,
        output_tokens=completion.usage.output_tokens,
        cost_usd=resources.price(target.provider, target.model, completion.usage),
    )


def _progress(db: Session, job_id: uuid.UUID, failed: bool | None) -> bool:
    """Record a heartbeat and maybe one finished example. Returns whether to cancel."""
    job = m.EvaluationJob
    values: dict[Any, Any] = {job.heartbeat_at: datetime.now(UTC)}
    if failed is not None:
        counter = job.failed_items if failed else job.completed_items
        values[counter] = counter + 1
    statement = update(job).where(job.id == job_id).values(values).returning(job.cancel_requested)
    return bool(db.scalar(statement))


def _touch(sessions: sessionmaker[Session], job_id: uuid.UUID) -> bool:
    with sessions() as db:
        cancel = _progress(db, job_id, None)
        db.commit()
        return cancel


def _finish(
    sessions: sessionmaker[Session],
    job_id: uuid.UUID,
    status: JobStatus | None = None,
    error: str | None = None,
) -> None:
    with sessions() as db:
        job = db.scalars(
            select(m.EvaluationJob).where(m.EvaluationJob.id == job_id).with_for_update()
        ).one()
        if status is None:
            if job.failed_items == 0:
                status = JobStatus.COMPLETED
            elif job.completed_items == 0:
                status, error = JobStatus.FAILED, "Every example failed"
            else:
                status = JobStatus.PARTIALLY_COMPLETED
        job.status, job.error, job.finished_at = status.value, error, datetime.now(UTC)
        db.commit()
        log.info("job_finished", job_id=str(job_id), status=status.value)
