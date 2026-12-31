from __future__ import annotations

from typing import Any

import pytest
import redis

from traceproof_api import ratelimit
from traceproof_api.ratelimit import RETRY_REDIS_AFTER, RateLimiter


class Unreachable:
    def __init__(self) -> None:
        self.asked = 0

    def pipeline(self) -> Any:
        self.asked += 1
        raise redis.ConnectionError


def test_an_outage_costs_one_wait_and_limits_still_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1_000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(ratelimit.time, "time", lambda: 1_000.0)
    client = Unreachable()
    limiter = RateLimiter(client)  # type: ignore[arg-type]
    assert [limiter.retry_after("a", 2) is None for _ in range(4)] == [True, True, False, False]
    assert client.asked == 1
    clock[0] += RETRY_REDIS_AFTER
    limiter.retry_after("a", 2)
    assert client.asked == 2, "asks again later, so that a recovery is noticed"
