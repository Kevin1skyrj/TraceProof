# Architecture

This file describes what exists. Planned work is in `PLAN.md`, and its status is in
`PROGRESS.md`.

## Components

| Package | Import name | Responsibility |
|---|---|---|
| `packages/core` | `traceproof_core` | Evaluation contract, datasets, comparison, gates, reports |
| `packages/providers` | `traceproof_providers` | LLM and embedding adapters, including offline ones |
| `packages/evaluators` | `traceproof_evaluators` | Evaluators, judge rubrics, evaluation runner |
| `packages/cli` | `traceproof_cli` | The `traceproof` command |
| `packages/database` | `traceproof_database` | SQLAlchemy models and Alembic migrations |
| `packages/observability` | `traceproof_observability` | Structured logs, Prometheus metrics |
| `packages/sdk` | `traceproof` | Tracing client; depends only on HTTPX |
| `apps/api` | `traceproof_api` | FastAPI backend |
| `apps/worker` | `traceproof_worker` | Celery worker that executes evaluation jobs |
| `legacy` | none | The original replay tool, unmodified |

## How a trace travels

1. `client.trace` opens a root span. A context variable holds the active span, so nesting
   works across `await` without passing anything around.
2. When the root ends, the trace and its finished spans enter a bounded in-memory queue.
   A full queue drops the new trace and counts it; the application never waits.
3. A background thread sends batches to `POST /api/v1/traces/batch`, retrying network errors
   and retryable statuses with jittered exponential backoff.
4. The API validates each trace on its own and stores it with its spans in one transaction.
   `UNIQUE (project_id, external_id)` makes a resend a no-op.

Delivery to the server is at least once and storage is once per trace id. Traces are lost
if the process is killed, the queue overflows or an outage outlasts the retries.

## How an evaluation job runs

1. The API commits a `QUEUED` job, then sends its id to the broker. A failed send is not an
   error: a periodic sweep resends jobs that were never picked up or went silent.
2. The worker takes a PostgreSQL advisory lock, so a message delivered twice runs once.
3. Each output is committed before it is evaluated. Results and progress counters commit
   together, and unique keys reject duplicates.
4. Temporary provider errors leave an example unfinished, and a later attempt runs only those.
   The last attempt records what is still failing and ends as `PARTIALLY_COMPLETED` or `FAILED`.

## Tenant isolation

- `require_project` is the only route to project data. Denied access returns the same 404
  as a missing row, so ids cannot be probed.
- Child tables reference `(project_id, id)`, so PostgreSQL rejects links between projects.
  A test inspects the live schema and fails if a new table omits this.

## Unknown is not zero

Token counts and costs are nullable from the SDK to the database. A trace total is unknown
when any model call in it did not report usage. Estimated cost uses prices that the
workspace configured; no prices ship with the project.
