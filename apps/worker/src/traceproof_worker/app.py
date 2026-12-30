"""Celery wiring. Start with ``celery -A traceproof_worker.app worker --beat``.

The jobs table is the source of truth and Redis only carries hints. A lost message is
therefore repaired by ``requeue_stalled``, and a duplicated one does nothing.
"""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import redis
import structlog
from celery import Celery, Task
from sqlalchemy import and_, create_engine, delete, or_, select
from sqlalchemy.orm import Session, sessionmaker

from traceproof_core.evaluation import JobStatus
from traceproof_database import models as m
from traceproof_database.migrate import normalize_url
from traceproof_evaluators.setup import resources_from_environment
from traceproof_observability.logs import configure_logging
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


@lru_cache
def sessions() -> sessionmaker[Session]:
    """Created on first use, which is after Celery forks, so no connection is shared."""
    settings = get_settings()
    engine = create_engine(
        normalize_url(settings.database_url.get_secret_value()),
        pool_size=settings.job_concurrency + 2,
        pool_pre_ping=True,
    )
    return sessionmaker(engine, expire_on_commit=False)


@lru_cache
def slots() -> ProviderSlots:
    return ProviderSlots(redis.Redis.from_url(get_settings().redis_url.get_secret_value()))


@app.task(name=RUN_JOB, bind=True, max_retries=None)  # type: ignore[untyped-decorator]
def run_job(self: Task[Any, Any], job_id: str) -> str:
    settings = get_settings()
    structlog.contextvars.bind_contextvars(job_id=job_id)
    verdict = execute_job(
        sessions(),
        uuid.UUID(job_id),
        resources_from_environment,
        slots=slots().slot,
        concurrency=settings.job_concurrency,
        max_attempts=settings.job_max_attempts,
        default_provider_limit=settings.default_provider_concurrency,
    )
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


def purge_traces(db: Session, now: datetime) -> int:
    """Deletes traces older than each workspace's retention, in short transactions."""
    total = 0
    for workspace in db.scalars(select(m.Workspace)).all():
        cutoff = now - timedelta(days=workspace.trace_retention_days)
        expired = (
            select(m.Trace.id)
            .join(m.Project, m.Project.id == m.Trace.project_id)
            .where(m.Project.workspace_id == workspace.id, m.Trace.started_at < cutoff)
            .limit(PURGE_BATCH)
        )
        while ids := db.scalars(expired).all():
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
