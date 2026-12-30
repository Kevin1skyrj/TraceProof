"""Provider slots and Celery settings. Redis is simulated by fakeredis."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import fakeredis
import pytest
from celery import Celery

from traceproof_worker.app import configure
from traceproof_worker.limits import ProviderSlots, SlotTimeout


@pytest.fixture
def redis_client() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis()


def test_slots_never_exceed_the_limit(redis_client):
    slots, lock = ProviderSlots(redis_client), threading.Lock()
    active = peak = 0

    def call(_: int) -> None:
        nonlocal active, peak
        with slots.slot("openai", 3):
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.01)
            with lock:
                active -= 1

    with ThreadPoolExecutor(12) as pool:
        list(pool.map(call, range(36)))
    assert 1 <= peak <= 3
    assert redis_client.zcard("provider-slots:openai") == 0


def test_waiting_ends_with_an_error_and_other_providers_are_unaffected(redis_client):
    slots = ProviderSlots(redis_client)
    with slots.slot("openai", 1):
        with slots.slot("gemini", 1):
            pass
        with pytest.raises(SlotTimeout), slots.slot("openai", 1, wait_seconds=0.05):
            pass


def test_a_slot_is_released_when_the_call_fails(redis_client):
    slots = ProviderSlots(redis_client)
    with pytest.raises(RuntimeError), slots.slot("openai", 1):
        raise RuntimeError
    with slots.slot("openai", 1, wait_seconds=0):
        pass


def test_a_crashed_holder_expires(redis_client):
    redis_client.zadd("provider-slots:openai", {"crashed": time.time() - 1})
    with ProviderSlots(redis_client).slot("openai", 1, wait_seconds=0):
        pass


def test_a_killed_workers_job_is_delivered_again():
    conf = configure(Celery("test"), "memory://").conf
    assert conf.task_acks_late and conf.task_reject_on_worker_lost
    assert conf.worker_prefetch_multiplier == 1
    assert conf.accept_content == ["json"]
