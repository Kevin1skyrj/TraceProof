"""Celery wiring. Start with ``celery -A traceproof_worker.app worker --beat --pool threads``.

Jobs wait for a database and for providers, so threads are enough and share one pool.

The jobs table is the source of truth and Redis only carries hints. A lost message is
therefore repaired by ``requeue_stalled``, and a duplicated one does nothing.
"""

from __future__ import annotations

import random
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import redis
import structlog
from celery import Celery, Task
from celery.signals import worker_ready
from prometheus_client import start_http_server
from pydantic import SecretStr
from sqlalchemy import Integer, and_, cast, create_engine, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from traceproof_core.evaluation import JobStatus
from traceproof_database import models as m
from traceproof_database.migrate import normalize_url
from traceproof_evaluators.setup import resources_from_environment
from traceproof_observability.logs import configure_logging
from traceproof_observability.metrics import JOB_DURATION, JOBS_FINISHED
from traceproof_observability.telemetry import configure_telemetry, observe_engine
from traceproof_worker.config import get_settings
from traceproof_worker.execute import Verdict, execute_job
from traceproof_worker.limits import ProviderSlots

log = structlog.get_logger()
RUN_JOB = "traceproof.run_job"
UNSENT_AFTER = timedelta(seconds=30)
STALLED_AFTER = timedelta(minutes=10)
PURGE_BATCH = 1_000


def configure(celery: Celery, broker_url: str) -> Celery:
    celery.conf.update(
        broker_url=broker_url,
        task_ignore_result=True,
        # Acknowledge after the work, so that a killed worker's job is delivered again.
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        # Otherwise Celery puts text of its own in front of each JSON log line.
        worker_redirect_stdouts=False,
        worker_prefetch_multiplier=1,
        broker_transport_options={"visibility_timeout": 3_600},
        broker_connection_retry_on_startup=True,
        task_serializer="json",
        accept_content=["json"],
        beat_schedule={
            "requeue-stalled": {"task": "traceproof.requeue_stalled", "schedule": 30.0},
            "purge-old-traces": {"task": "traceproof.purge_old_traces", "schedule": 3_600.0},
        },
    )
    return celery


app = Celery("traceproof")


@app.on_configure.connect  # type: ignore[untyped-decorator]
def _load_settings(sender: Celery, **_: Any) -> None:
    """Deferred until first use, so importing this module needs no environment."""
    settings = get_settings()
    configure_logging(settings.log_level)
    configure(sender, settings.redis_url.get_secret_value())
    configure_telemetry("traceproof-worker")


@worker_ready.connect  # type: ignore[untyped-decorator]
def _serve_metrics(**_: Any) -> None:
    if port := get_settings().metrics_port:
        start_http_server(port)


def create_sessions(database_url: SecretStr, job_concurrency: int) -> sessionmaker[Session]:
    engine = create_engine(
        normalize_url(database_url.get_secret_value()),
        pool_size=job_concurrency + 2,
        pool_pre_ping=True,
        hide_parameters=True,  # they hold prompts and answers, and errors are logged
    )
    observe_engine(engine, configure_telemetry("traceproof-worker"))
    return sessionmaker(engine, expire_on_commit=False)


@lru_cache
def sessions() -> sessionmaker[Session]:
    """Created on first use, which is after Celery forks, so no connection is shared."""
    settings = get_settings()
    return create_sessions(settings.database_url, settings.job_concurrency)


@lru_cache
def slots() -> ProviderSlots:
    return ProviderSlots(redis.Redis.from_url(get_settings().redis_url.get_secret_value()))


@app.task(name=RUN_JOB, bind=True, max_retries=None)  # type: ignore[untyped-decorator]
def run_job(self: Task[Any, Any], job_id: str) -> str:
    settings = get_settings()
    # Threads are reused, so the id must not stay behind for the next task.
    with structlog.contextvars.bound_contextvars(job_id=job_id), JOB_DURATION.time():
        verdict = execute_job(
            sessions(),
            uuid.UUID(job_id),
            resources_from_environment,
            slots=slots().slot,
            concurrency=settings.job_concurrency,
            max_attempts=settings.job_max_attempts,
            default_provider_limit=settings.default_provider_concurrency,
            max_provider_limit=settings.max_provider_concurrency,
            provider_workspaces=settings.allowed_workspaces,
        )
    JOBS_FINISHED.labels(verdict.value).inc()
    if verdict is Verdict.RETRY:
        # execute_job counts attempts in the database, so this cannot repeat forever.
        delay = min(300.0, 5.0 * 2**self.request.retries)
        raise self.retry(countdown=random.uniform(delay / 2, delay))  # noqa: S311
    return verdict.value


def stalled_jobs(db: Session, now: datetime) -> list[uuid.UUID]:
    """Queued jobs whose message was lost, and running jobs whose worker went silent."""
    job = m.EvaluationJob
    unsent = and_(job.status == JobStatus.QUEUED.value, job.created_at < now - UNSENT_AFTER)
    silent = and_(job.status == JobStatus.RUNNING.value, job.heartbeat_at < now - STALLED_AFTER)
    return list(db.scalars(select(job.id).where(or_(unsent, silent)).limit(1_000)))


@app.task(name="traceproof.requeue_stalled")  # type: ignore[untyped-decorator]
def requeue_stalled() -> int:
    with sessions()() as db:
        ids = stalled_jobs(db, datetime.now(UTC))
    for job_id in ids:
        run_job.delay(str(job_id))
    if ids:
        log.warning("jobs_requeued", count=len(ids))
    return len(ids)


def _keep_usage(db: Session, trace_ids: Sequence[uuid.UUID]) -> None:
    """Adds the model calls of these traces to the hourly totals, so cost history survives."""
    span, usage = m.Span, m.UsageMetric
    keys = [
        span.project_id,
        func.date_trunc("hour", span.started_at, "UTC"),
        func.coalesce(span.provider, "unknown"),
        func.coalesce(span.model, "unknown"),
    ]
    no_tokens = span.input_tokens.is_(None) | (
        span.output_tokens.is_(None) & (span.kind != "embedding")
    )
    totals = {
        "requests": func.count(),
        "errors": func.sum(cast(span.status == "error", Integer)),
        "input_tokens": func.coalesce(func.sum(span.input_tokens), 0),
        "output_tokens": func.coalesce(func.sum(span.output_tokens), 0),
        "tokens_unknown": func.sum(cast(no_tokens, Integer)),
        "estimated_cost_usd": func.coalesce(func.sum(span.estimated_cost_usd), 0),
        "cost_unknown": func.sum(cast(span.estimated_cost_usd.is_(None), Integer)),
    }
    source = (
        select(func.gen_random_uuid(), *keys, *totals.values())
        .where(span.trace_id.in_(trace_ids), span.kind.in_(("llm", "embedding")))
        .group_by(*keys)
    )
    names = ["project_id", "bucket", "provider", "model"]
    statement = pg_insert(usage).from_select(["id", *names, *totals], source)
    added = {name: getattr(usage, name) + statement.excluded[name] for name in totals}
    db.execute(statement.on_conflict_do_update(index_elements=names, set_=added))


def purge_traces(db: Session, now: datetime) -> int:
    """Deletes traces older than each workspace's retention, in short transactions."""
    total = 0
    for workspace in db.execute(select(m.Workspace.id, m.Workspace.trace_retention_days)).all():
        try:
            total += _purge_workspace(
                db, workspace.id, now - timedelta(days=workspace.trace_retention_days)
            )
        except SQLAlchemyError as exc:
            # The data of one workspace must not keep the others' past their retention.
            db.rollback()
            log.error("purge_failed", workspace_id=str(workspace.id), error=type(exc).__name__)
    return total


def _purge_workspace(db: Session, workspace_id: uuid.UUID, cutoff: datetime) -> int:
    total = 0
    expired = (
        select(m.Trace.id)
        .join(m.Project, m.Project.id == m.Trace.project_id)
        .where(m.Project.workspace_id == workspace_id, m.Trace.started_at < cutoff)
        .limit(PURGE_BATCH)
        # Two purges at once must not add the same trace to the totals twice.
        .with_for_update(of=m.Trace, skip_locked=True)
    )
    while ids := db.scalars(expired).all():
        _keep_usage(db, ids)
        db.execute(delete(m.Trace).where(m.Trace.id.in_(ids)))
        db.commit()
        total += len(ids)
    return total


@app.task(name="traceproof.purge_old_traces")  # type: ignore[untyped-decorator]
def purge_old_traces() -> int:
    with sessions()() as db:
        count = purge_traces(db, datetime.now(UTC))
    log.info("traces_purged", count=count)
    return count
