"""SDK behaviour, observed through the HTTP requests it sends."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest

from traceproof import TraceProof


class Server:
    """Records batches. ``replies`` are used in order, then every request succeeds."""

    def __init__(self) -> None:
        self.batches: list[list[dict[str, Any]]] = []
        self.requests: list[httpx.Request] = []
        self.replies: list[httpx.Response | Exception] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else httpx.Response(202)
        if isinstance(reply, Exception):
            raise reply
        if reply.is_success:
            self.batches.append(json.loads(request.content)["traces"])
        return reply

    @property
    def traces(self) -> list[dict[str, Any]]:
        return [trace for batch in self.batches for trace in batch]


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def make(server: Server) -> Iterator[Callable[..., TraceProof]]:
    clients: list[TraceProof] = []

    def factory(**options: Any) -> TraceProof:
        defaults = {"backoff_base": 0.001, "transport": httpx.MockTransport(server)}
        clients.append(TraceProof("secret-key", "demo", **(defaults | options)))
        return clients[-1]

    yield factory
    for client in clients:
        client.shutdown(1)


def spans_by_name(trace: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {span["name"]: span for span in trace["spans"]}


def test_nested_spans_form_a_tree(make, server) -> None:
    client = make()

    @client.trace(name="financial_query", session_id="s1", user_id="u1", tags=["demo"])
    def answer(question: str, limit: int = 3) -> str:
        with client.span("retrieval", kind="retrieval"), client.span("search"):
            pass
        with client.span("generate", kind="llm") as span:
            span.set_model("m1", provider="local", parameters={"temperature": 0})
            span.set_usage(input_tokens=10, output_tokens=2)
        return "42"

    assert answer("why?") == "42"
    assert client.flush(5)
    [trace] = server.traces
    spans = spans_by_name(trace)
    root = spans["financial_query"]
    assert (trace["session_id"], trace["user_id"], trace["tags"]) == ("s1", "u1", ["demo"])
    assert root["parent_id"] is None
    assert root["input"] == {"question": "why?"}
    assert root["output"] == "42"
    assert spans["retrieval"]["parent_id"] == spans["generate"]["parent_id"] == root["id"]
    assert spans["search"]["parent_id"] == spans["retrieval"]["id"]
    assert spans["generate"]["input_tokens"] == 10
    assert "estimated_cost_usd" not in spans["generate"]  # unknown, so not reported as 0
    assert server.requests[0].headers["authorization"] == "Bearer secret-key"


async def test_concurrent_async_traces_do_not_mix(make, server) -> None:
    client = make()

    @client.trace(name="root")
    async def ask(n: int) -> int:
        await asyncio.sleep(0.001 * (n % 3))
        async with client.span(f"child-{n}"):
            await asyncio.sleep(0.001)
        return n

    assert await asyncio.gather(*(ask(n) for n in range(20))) == list(range(20))
    assert client.flush(5)
    assert len({t["id"] for t in server.traces}) == 20
    for trace in server.traces:
        spans = spans_by_name(trace)
        n = spans["root"]["output"]
        assert set(spans) == {"root", f"child-{n}"}
        assert spans[f"child-{n}"]["parent_id"] == spans["root"]["id"]


def test_bind_carries_the_span_into_threads(make, server) -> None:
    client = make()

    def work(n: int) -> None:
        with client.span(f"w{n}"):
            pass

    with ThreadPoolExecutor(4) as pool, client.trace("root"):
        list(pool.map(client.bind(work), range(8)))
    assert client.flush(5)
    [trace] = server.traces
    assert len(trace["spans"]) == 9


def test_application_errors_are_recorded_and_reraised(make, server) -> None:
    client = make()

    @client.trace()
    def fail() -> None:
        raise ValueError("bad input")

    with pytest.raises(ValueError, match="bad input"):
        fail()
    client.flush(5)
    [span] = server.traces[0]["spans"]
    assert (span["status"], span["error_type"]) == ("error", "ValueError")
    assert client.current_span() is None


def test_secrets_are_redacted_but_token_counts_are_not(make, server) -> None:
    client = make()
    with client.trace("t") as span:
        span.set_input({"headers": [{"Authorization": "abc"}], "api_key": "abc", "q": "hi"})
        span.set_attributes(access_token="abc", input_tokens=5)
    client.flush(5)
    [span] = server.traces[0]["spans"]
    assert "abc" not in json.dumps(server.traces)
    assert span["input"]["q"] == "hi"
    assert span["attributes"]["input_tokens"] == 5


def test_failing_redactor_hides_the_value_and_spares_the_app(make, server) -> None:
    def broken(value: Any) -> Any:
        raise RuntimeError("bug")

    client = make(redactor=broken)

    @client.trace()
    def f(x: str) -> str:
        return x

    assert f("private") == "private"
    client.flush(5)
    assert "private" not in json.dumps(server.traces)


def test_awkward_values_are_serialized(make, server) -> None:
    class Hostile:
        def __repr__(self) -> str:
            raise RuntimeError

    loop: list[Any] = []
    loop.append(loop)
    client = make(max_chars=10)
    for value in (float("nan"), b"abc", loop, Hostile(), "a\x00b", "x" * 50, {1: {2, 3}}):
        with client.trace("t") as span:
            span.set_output(value)
    assert client.flush(5)
    outputs = [t["spans"][0]["output"] for t in server.traces]
    assert outputs[0] == "nan"
    assert outputs[1] == "<3 bytes>"
    assert "RuntimeError" in outputs[3]
    assert "\x00" not in outputs[4]
    assert "40 characters truncated" in outputs[5]


def test_redaction_happens_before_truncation(make, server) -> None:
    client = make(max_chars=10, redactor=lambda v: v.replace("sk-123456", "***"))
    with client.trace("t") as span:
        span.set_output("key is sk-123456")
    client.flush(5)
    assert "sk-" not in json.dumps(server.traces)


def test_long_collections_are_truncated_once(make, server) -> None:
    client = make()
    with client.trace("t") as span:
        span.set_output(list(range(1500)))
    client.flush(5)
    output = server.traces[0]["spans"][0]["output"]
    assert len(output) == 1001
    assert output[-1] == "… 500 items truncated"


def test_traces_the_server_refuses_are_counted(make, server) -> None:
    server.replies = [httpx.Response(200, json={"rejected": [{"index": 0}]})]
    client = make(batch_size=2, flush_interval=60)
    for _ in range(2):
        with client.trace("t"):
            pass
    assert client.flush(5)
    assert (client.stats.exported, client.stats.dropped_failed) == (1, 1)


def test_transient_failures_are_retried(make, server) -> None:
    server.replies = [httpx.ConnectError("down"), httpx.Response(503), httpx.Response(429)]
    client = make()
    with client.trace("t"):
        pass
    assert client.flush(5)
    assert len(server.traces) == 1
    assert (client.stats.retries, client.stats.exported) == (3, 1)


def test_rejected_batches_are_not_retried(make, server) -> None:
    server.replies = [httpx.Response(401)]
    client = make()
    with client.trace("t"):
        pass
    assert client.flush(5)
    assert len(server.requests) == 1
    assert client.stats.dropped_failed == 1


def test_exporter_survives_an_outage(make, server) -> None:
    server.replies = [httpx.ConnectError("down")] * 2
    client = make(max_retries=1)
    with client.trace("lost"):
        pass
    client.flush(5)
    with client.trace("kept"):
        pass
    client.flush(5)
    assert [t["spans"][0]["name"] for t in server.traces] == ["kept"]


def test_full_queue_drops_without_blocking() -> None:
    release = threading.Event()

    def stuck(request: httpx.Request) -> httpx.Response:
        release.wait(5)
        return httpx.Response(202)

    client = TraceProof(
        "k", "p", batch_size=1, max_queue_size=3, transport=httpx.MockTransport(stuck)
    )
    started = time.perf_counter()
    for _ in range(50):
        with client.trace("t"):
            pass
    assert time.perf_counter() - started < 1
    release.set()
    assert client.shutdown(5)
    stats = client.stats
    assert stats.dropped_queue_full >= 46
    assert stats.exported + stats.dropped_queue_full == 50


def test_traces_are_sent_in_batches(make, server) -> None:
    client = make(batch_size=10, flush_interval=60)
    for _ in range(25):
        with client.trace("t"):
            pass
    assert client.flush(5)
    assert sum(len(b) for b in server.batches) == 25
    assert max(len(b) for b in server.batches) == 10


def test_shutdown_delivers_what_is_queued(make, server) -> None:
    client = make(flush_interval=60)
    with client.trace("t"):
        pass
    assert client.shutdown(5)
    assert len(server.traces) == 1


def test_shutdown_does_not_wait_out_a_long_backoff(make, server) -> None:
    server.replies = [httpx.Response(503, headers={"retry-after": "30"})]
    client = make(batch_size=1)
    with client.trace("t"):
        pass
    started = time.perf_counter()
    assert client.shutdown(0.2)
    assert time.perf_counter() - started < 2
    assert client.stats.dropped_failed == 1


@pytest.mark.parametrize("options", [{"sample_rate": 0.0}, {"enabled": False}])
def test_unsampled_traces_send_nothing(make, server, options) -> None:
    client = make(**options)
    with client.trace("t"), client.span("child") as span:
        assert not span.is_recording
    assert client.flush(5)
    assert server.requests == []


def test_span_outliving_its_trace_is_counted(make, server) -> None:
    client = make()
    with client.trace("root"):
        late = client.span("late")
        late.__enter__()
    late._active[0]._end()
    client.flush(5)
    assert [s["name"] for s in server.traces[0]["spans"]] == ["root"]
    assert client.late_spans == 1


def test_generators_are_refused_with_guidance(make) -> None:
    client = make()
    with pytest.raises(TypeError, match="generator"):

        @client.trace()
        def stream():
            yield 1
