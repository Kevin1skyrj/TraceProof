"""Prometheus metrics. Labels use route templates, never raw paths or identifiers."""

from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter(
    "traceproof_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "traceproof_http_request_duration_seconds", "HTTP request duration", ["method", "route"]
)
TRACES_INGESTED = Counter("traceproof_traces_ingested_total", "Traces received", ["result"])
RATE_LIMITER_ERRORS = Counter(
    "traceproof_rate_limiter_errors_total", "Checks that fell back to local memory"
)
