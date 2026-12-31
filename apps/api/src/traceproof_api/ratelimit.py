"""Fixed-window rate limiting, shared through Redis when it is available."""

from __future__ import annotations

import threading
import time
from typing import cast

import redis
import structlog

from traceproof_observability.metrics import RATE_LIMITER_ERRORS

log = structlog.get_logger()
WINDOW_SECONDS = 60
# After a failure, requests go without Redis for this long instead of each waiting for it.
RETRY_REDIS_AFTER = 30.0


class RateLimiter:
    """If Redis fails, each process limits on its own: less exact, but never unlimited."""

    def __init__(self, client: redis.Redis | None) -> None:
        self._redis = client
        self._lock = threading.Lock()
        self._window = 0
        self._redis_from = 0.0
        self._counts: dict[str, int] = {}

    def retry_after(self, key: str, limit: int) -> int | None:
        """Count one request. Returns the seconds to wait when over the limit."""
        now = time.time()
        window = int(now // WINDOW_SECONDS)
        if self._count(key, window) <= limit:
            return None
        return max(1, int((window + 1) * WINDOW_SECONDS - now))

    def _count(self, key: str, window: int) -> int:
        if self._redis is not None and time.monotonic() >= self._redis_from:
            try:
                name = f"ratelimit:{key}:{window}"
                pipe = self._redis.pipeline()
                pipe.incr(name)
                pipe.expire(name, WINDOW_SECONDS * 2)
                return cast(int, pipe.execute()[0])
            except redis.RedisError as exc:
                self._redis_from = time.monotonic() + RETRY_REDIS_AFTER
                RATE_LIMITER_ERRORS.inc()
                log.warning("rate_limiter_fallback", error=type(exc).__name__)
        with self._lock:
            if window != self._window:
                self._window, self._counts = window, {}
            self._counts[key] = self._counts.get(key, 0) + 1
            return self._counts[key]
