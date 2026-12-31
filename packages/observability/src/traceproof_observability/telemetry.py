"""OpenTelemetry for TraceProof itself, not for the applications it observes.

Off unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. The exporter reads the other standard
``OTEL_*`` variables on its own. Spans hold routes and SQL text, never bodies or parameters.
"""

from __future__ import annotations

import os
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.celery import CeleryInstrumentor
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_provider: TracerProvider | None = None


def configure_telemetry(service: str) -> TracerProvider | None:
    """Starts exporting spans, once per process. Returns None when it is off."""
    global _provider
    if _provider is None and os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        _provider = TracerProvider(resource=Resource.create({"service.name": service}))
        _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(_provider)
        # On both sides of the queue, so that a job continues the trace of its request.
        CeleryInstrumentor().instrument(  # type: ignore[no-untyped-call]
            tracer_provider=_provider
        )
    return _provider


def observe_app(app: Any, provider: TracerProvider | None) -> None:
    if provider:
        FastAPIInstrumentor.instrument_app(
            app,
            tracer_provider=provider,
            excluded_urls="health/.*,metrics",
            exclude_spans=["receive", "send"],  # one span per message says nothing new
        )


def observe_engine(engine: Any, provider: TracerProvider | None) -> None:
    if provider:
        SQLAlchemyInstrumentor().instrument(engine=engine, tracer_provider=provider)
