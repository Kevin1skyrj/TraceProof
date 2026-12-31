from __future__ import annotations

import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import create_engine, text

from traceproof_observability.logs import add_trace_ids
from traceproof_observability.telemetry import configure_telemetry, observe_app, observe_engine


@pytest.fixture
def recorded() -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def test_it_is_off_without_an_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert configure_telemetry("test") is None


def test_a_query_is_part_of_its_request_and_hides_parameters(
    recorded: tuple[TracerProvider, InMemorySpanExporter],
) -> None:
    provider, exporter = recorded
    engine = create_engine("sqlite://")
    observe_engine(engine, provider)
    app = FastAPI()
    logged: dict[str, Any] = {}

    @app.get("/things/{thing_id}")
    def thing(thing_id: str) -> str:
        logged.update(add_trace_ids(None, "", {}))
        with engine.connect() as db:
            return str(db.scalar(text("SELECT :value"), {"value": f"private-{thing_id}"}))

    @app.get("/health/live")
    def live() -> str:
        return "ok"

    observe_app(app, provider)
    client = TestClient(app)
    assert client.get("/things/7").json() == "private-7"
    client.get("/health/live")

    spans = exporter.get_finished_spans()
    request = next(s for s in spans if s.kind is trace.SpanKind.SERVER)
    query = next(s for s in spans if "SELECT" in s.name)
    assert request.name == "GET /things/{thing_id}"
    assert request.context and query.context
    assert query.context.trace_id == request.context.trace_id
    assert logged["trace_id"] == trace.format_trace_id(request.context.trace_id)
    assert "private" not in "".join(s.to_json() for s in spans)
    assert "health" not in "".join(s.name for s in spans)


def test_a_line_outside_a_request_has_no_trace_id() -> None:
    assert add_trace_ids(None, "", {"event": "x"}) == {"event": "x"}


def test_spans_reach_a_collector() -> None:
    received: list[tuple[str, bytes]] = []

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["content-length"]))
            received.append((self.path, body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: Any) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Collector)
    Thread(target=server.serve_forever, daemon=True).start()
    # A process of its own, because the provider is global.
    code = (
        "from traceproof_observability.telemetry import configure_telemetry\n"
        "p = configure_telemetry('checked')\n"
        "p.get_tracer('t').start_span('work').end()\n"
        "p.shutdown()\n"
    )
    env = os.environ | {
        "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}",
        "OTEL_EXPORTER_OTLP_COMPRESSION": "none",
    }
    subprocess.run([sys.executable, "-c", code], env=env, check=True, timeout=60)
    server.shutdown()
    ((path, body),) = received
    assert path == "/v1/traces"
    (resource,) = ExportTraceServiceRequest.FromString(body).resource_spans
    names = {a.key: a.value.string_value for a in resource.resource.attributes}
    assert names["service.name"] == "checked"
    assert resource.scope_spans[0].spans[0].name == "work"
