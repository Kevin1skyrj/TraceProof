"""Background delivery: a bounded queue, batching, and retries with backoff."""

from __future__ import annotations

import logging
import os
import random
import threading
import time
import weakref
from collections import deque
from dataclasses import dataclass, replace
from typing import Any

import httpx

logger = logging.getLogger("traceproof")
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
MAX_BACKOFF_SECONDS = 30.0


@dataclass
class ExportStats:
    exported: int = 0
    dropped_queue_full: int = 0
    dropped_failed: int = 0
    dropped_shutdown: int = 0
    retries: int = 0


class BatchExporter:
    def __init__(
        self,
        http: httpx.Client,
        *,
        batch_size: int,
        max_queue_size: int,
        flush_interval: float,
        max_retries: int,
        backoff_base: float,
    ) -> None:
        self._http = http
        self._batch_size = batch_size
        self._max_queue_size = max_queue_size
        self._flush_interval = flush_interval
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._reset()
        if hasattr(os, "register_at_fork"):
            ref = weakref.ref(self)

            def reset_child() -> None:
                if exporter := ref():
                    exporter._reset()

            os.register_at_fork(after_in_child=reset_child)

    def _reset(self) -> None:
        """Start empty. After a fork the parent still owns, and will send, its own queue."""
        self._changed = threading.Condition()
        self._abort = threading.Event()
        self._queue: deque[dict[str, Any]] = deque()
        self._in_flight = 0
        self._flush_requested = False
        self._closed = False
        self._thread: threading.Thread | None = None
        self._stats = ExportStats()

    @property
    def stats(self) -> ExportStats:
        with self._changed:
            return replace(self._stats)

    def submit(self, item: dict[str, Any]) -> None:
        """Never blocks on the network. When the queue is full the new item is dropped."""
        with self._changed:
            if self._closed:
                self._stats.dropped_shutdown += 1
                return
            if len(self._queue) >= self._max_queue_size:
                self._stats.dropped_queue_full += 1
                return
            self._queue.append(item)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="traceproof-exporter", daemon=True
                )
                self._thread.start()
            if len(self._queue) >= self._batch_size:
                self._changed.notify_all()

    def flush(self, timeout: float) -> bool:
        """Wait until everything queued was delivered or dropped. False on timeout."""
        with self._changed:
            self._flush_requested = True
            self._changed.notify_all()
            return self._changed.wait_for(lambda: not self._queue and not self._in_flight, timeout)

    def shutdown(self, timeout: float) -> bool:
        with self._changed:
            self._closed = True
            self._changed.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                self._abort.set()  # wakes a backoff sleep; a live request ends at its timeout
                thread.join(0.5)
        with self._changed:
            self._stats.dropped_shutdown += len(self._queue)
            self._queue.clear()
        return thread is None or not thread.is_alive()

    def _run(self) -> None:
        while batch := self._next_batch():
            delivered = False
            try:
                delivered = self._deliver(batch)
            except Exception:
                logger.warning("Dropped %d traces: export failed", len(batch), exc_info=True)
            with self._changed:
                if delivered:
                    self._stats.exported += len(batch)
                else:
                    self._stats.dropped_failed += len(batch)
                self._in_flight = 0
                self._changed.notify_all()

    def _next_batch(self) -> list[dict[str, Any]]:
        """Block until a batch is due. An empty list means the exporter is closed."""

        def due() -> bool:
            return self._closed or self._flush_requested or len(self._queue) >= self._batch_size

        with self._changed:
            while True:
                self._changed.wait_for(due, self._flush_interval)
                if self._queue and not self._abort.is_set():
                    size = min(self._batch_size, len(self._queue))
                    batch = [self._queue.popleft() for _ in range(size)]
                    self._in_flight = size
                    return batch
                self._flush_requested = False
                if self._closed:
                    return []

    def _count_rejected(self, response: httpx.Response, size: int) -> None:
        """The server stores valid traces and lists the ones it refused."""
        try:
            rejected = min(size, len(response.json()["rejected"]))
        except (ValueError, KeyError, TypeError):
            return
        if rejected:
            logger.warning("The server rejected %d of %d traces", rejected, size)
            with self._changed:
                self._stats.exported -= rejected
                self._stats.dropped_failed += rejected

    def _deliver(self, batch: list[dict[str, Any]]) -> bool:
        for attempt in range(self._max_retries + 1):
            retry_after: float | None = None
            try:
                response = self._http.post("/api/v1/traces/batch", json={"traces": batch})
                if response.is_success:
                    self._count_rejected(response, len(batch))
                    return True
                reason = f"HTTP {response.status_code}"
                if response.status_code not in RETRYABLE_STATUS:
                    logger.warning("Dropped %d traces: %s", len(batch), reason)
                    return False
                retry_after = _retry_after(response)
            except httpx.TransportError as exc:
                reason = type(exc).__name__
            if attempt == self._max_retries:
                break
            with self._changed:
                self._stats.retries += 1
            # Full jitter, so many clients do not retry in step after an outage.
            ceiling = min(MAX_BACKOFF_SECONDS, self._backoff_base * 2**attempt)
            delay = retry_after if retry_after is not None else random.uniform(0, ceiling)  # noqa: S311
            if self._abort.wait(delay):
                return False
        logger.warning("Dropped %d traces after retries: %s", len(batch), reason)
        return False


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return min(MAX_BACKOFF_SECONDS, max(0.0, float(response.headers["retry-after"])))
    except (KeyError, ValueError):
        return None


def monotonic_ms() -> float:
    return time.perf_counter() * 1_000
