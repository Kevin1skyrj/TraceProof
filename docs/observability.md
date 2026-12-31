# Observability

Two different things have this name here: what TraceProof shows about your LLM application, and what
it reports about itself.

## Your application

| Page | Figures |
|---|---|
| Overview | Requests, error rate, latency, time to first token, tokens, cost, pass rate, error types, tool failures |
| Model performance | P50, P95 and P99 over time, figures by model, slowest steps |
| Cost | Estimated cost and tokens by model, over time |
| Evaluators | What each evaluator measures and needs |

**Cost is an estimate**: tokens times the prices that an admin entered in the settings, with source and
date. A model without a price has an unknown cost, and the page says how many calls that affects.
No prices are built in, and nothing is compared with a provider's invoice.

Percentiles are computed from all traces in the period, not from averages of averages.

## TraceProof itself

**Logs** are JSON lines with `request_id`, and `job_id` in the worker. With tracing on they also have
`trace_id` and `span_id`. They contain routes and never bodies, prompts or keys.

**Metrics** for Prometheus are at `/metrics` of the API, and on port 9100 of the worker in Docker:

| Metric | Labels |
|---|---|
| `traceproof_http_requests_total` | method, route, status |
| `traceproof_http_request_duration_seconds` | method, route |
| `traceproof_traces_ingested_total` | result |
| `traceproof_rate_limiter_errors_total` | |
| `traceproof_jobs_total` | verdict |
| `traceproof_job_duration_seconds` | |

Labels hold route templates, so their number stays small.

**Traces** go to any OpenTelemetry collector when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. A job continues
the trace of the request that started it.

**Health.** `/health/live` says that the process runs. `/health/ready` also needs the database. Redis is
not part of it, because the API works without Redis.

## Try it

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 docker compose --profile monitoring up --detach --wait
```

Prometheus is at <http://localhost:9090> and Jaeger at <http://localhost:16686>. The
[alert rules](../infrastructure/monitoring/alerts.yml) cover a missing process, API errors, slow
requests and repeated job retries. They are starting points; no Alertmanager is set up.
