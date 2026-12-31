"""Tells the workers about a new job."""

from __future__ import annotations

import uuid

import structlog
from celery import Celery

log = structlog.get_logger()
RUN_JOB = "traceproof.run_job"  # the name registered in traceproof_worker.app


class Dispatcher:
    """A failed send is not an error: the job row is committed and a sweep picks it up."""

    def __init__(self, broker_url: str | None) -> None:
        self._celery = Celery("traceproof-api", broker=broker_url) if broker_url else None
        if self._celery:
            self._celery.conf.broker_transport_options = {
                "socket_timeout": 2,
                "socket_connect_timeout": 2,
                "visibility_timeout": 3_600,
            }

    def close(self) -> None:
        if self._celery:
            self._celery.close()
            self._celery.pool.force_close_all()

    def send(self, job_id: uuid.UUID) -> bool:
        if self._celery is None:
            return False
        try:
            self._celery.send_task(RUN_JOB, args=[str(job_id)], retry=False, ignore_result=True)
        except Exception as exc:
            log.warning("dispatch_failed", job_id=str(job_id), error=type(exc).__name__)
            return False
        return True
