"""A worker for development that needs no Redis: ``python -m traceproof_worker.local``.

It polls the jobs table and runs one job at a time. Provider limits hold within this process.
"""

from __future__ import annotations

import argparse
import threading
import uuid
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from traceproof_core.evaluation import JobStatus
from traceproof_database import models as m
from traceproof_evaluators.setup import resources_from_environment
from traceproof_observability.logs import configure_logging
from traceproof_worker.app import create_sessions, purge_traces
from traceproof_worker.config import LocalSettings
from traceproof_worker.execute import Verdict, execute_job

log = structlog.get_logger()


class LocalSlots:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._semaphores: dict[tuple[str, int], threading.BoundedSemaphore] = {}

    @contextmanager
    def slot(self, name: str, limit: int) -> Iterator[None]:
        with self._lock:
            key = (name, limit)
            semaphore = self._semaphores.setdefault(key, threading.BoundedSemaphore(limit))
        with semaphore:
            yield


def open_jobs(db: Session) -> list[uuid.UUID]:
    job = m.EvaluationJob
    states = (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
    return list(db.scalars(select(job.id).where(job.status.in_(states)).order_by(job.created_at)))


def run_once(
    sessions: sessionmaker[Session],
    settings: LocalSettings,
    not_before: dict[uuid.UUID, datetime],
    slots: LocalSlots,
) -> int:
    """Runs every job that is due. Returns how many were run."""
    with sessions() as db:
        jobs = open_jobs(db)
    ran = 0
    for job_id in jobs:
        if not_before[job_id] > datetime.now(UTC):
            continue
        verdict = execute_job(
            sessions,
            job_id,
            resources_from_environment,
            slots=slots.slot,
            concurrency=settings.job_concurrency,
            max_attempts=settings.job_max_attempts,
            default_provider_limit=settings.default_provider_concurrency,
            max_provider_limit=settings.max_provider_concurrency,
            provider_workspaces=settings.allowed_workspaces,
        )
        if verdict is Verdict.RETRY:
            not_before[job_id] = datetime.now(UTC) + timedelta(seconds=settings.retry_seconds)
        ran += verdict is not Verdict.BUSY
    return ran


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run what is due, then exit")
    args = parser.parse_args()
    settings = LocalSettings()
    configure_logging(settings.log_level)
    sessions = create_sessions(settings.database_url, settings.job_concurrency)
    not_before: dict[uuid.UUID, datetime] = defaultdict(lambda: datetime.min.replace(tzinfo=UTC))
    slots, next_purge = LocalSlots(), datetime.now(UTC)
    log.info("local_worker_started")
    try:
        while True:
            ran = run_once(sessions, settings, not_before, slots)
            if args.once:
                return
            if datetime.now(UTC) >= next_purge:
                with sessions() as db:
                    purge_traces(db, datetime.now(UTC))
                next_purge = datetime.now(UTC) + timedelta(hours=1)
            if not ran:
                threading.Event().wait(1)
    except KeyboardInterrupt:
        log.info("local_worker_stopped")


if __name__ == "__main__":
    main()
