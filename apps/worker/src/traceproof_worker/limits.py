"""A semaphore shared by all workers, so a provider's limit holds across processes."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import redis


class SlotTimeout(Exception):
    """No slot became free in time."""


class ProviderSlots:
    """Holders live in a sorted set scored by expiry, so a crashed worker's slot frees itself."""

    def __init__(self, client: redis.Redis, lease_seconds: float = 600.0) -> None:
        self._redis = client
        self._lease = lease_seconds

    @contextmanager
    def slot(self, name: str, limit: int, wait_seconds: float = 120.0) -> Iterator[None]:
        key, member = f"provider-slots:{name}", uuid.uuid4().hex
        deadline = time.monotonic() + wait_seconds
        pause = 0.01
        while not self._acquire(key, member, limit):
            if time.monotonic() >= deadline:
                raise SlotTimeout(name)
            time.sleep(pause)
            pause = min(pause * 2, 0.5)
        try:
            yield
        finally:
            self._redis.zrem(key, member)

    def _acquire(self, key: str, member: str, limit: int) -> bool:
        now = time.time()
        pipe = self._redis.pipeline(transaction=True)
        pipe.zremrangebyscore(key, "-inf", now)
        pipe.zcard(key)
        pipe.zadd(key, {member: now + self._lease})
        pipe.expire(key, int(self._lease) + 1)
        # MULTI/EXEC runs these together, so the count cannot change before our own entry.
        if pipe.execute()[1] < limit:
            return True
        self._redis.zrem(key, member)
        return False
