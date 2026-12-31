# Architecture

## Components

| Package | Import name | Responsibility |
|---|---|---|
| `packages/core` | `traceproof_core` | Evaluation contract, datasets, comparison, gates, reports, cost |
| `packages/providers` | `traceproof_providers` | Model and embedding adapters, including offline ones |
| `packages/evaluators` | `traceproof_evaluators` | Evaluators, judge rubrics, evaluation runner |
| `packages/database` | `traceproof_database` | SQLAlchemy models and Alembic migrations |
| `packages/observability` | `traceproof_observability` | Logs, metrics and traces of TraceProof itself |
| `packages/cli` | `traceproof_cli` | The `traceproof` command |
| `packages/sdk` | `traceproof` | Tracing client; depends only on HTTPX |
| `apps/api` | `traceproof_api` | FastAPI backend: routes, services, permissions |
| `apps/worker` | `traceproof_worker` | Runs evaluation jobs, retention and recovery sweeps |
| `apps/web` | | Next.js dashboard |
| `examples` | `traceproof_examples` | Three demo applications, the benchmark and the demo data |

`core` knows nothing of the database or HTTP. That is why the CLI can evaluate and gate without a
server, using the same code as the worker.

```mermaid
flowchart BT
    providers --> core
    evaluators --> providers
    cli --> evaluators
    worker --> evaluators
    worker --> database
    api --> evaluators
    api --> database
    sdk[sdk: standalone]
    web[web: HTTP only]
```

## How a trace travels

```mermaid
sequenceDiagram
    participant A as Application
    participant S as SDK thread
    participant P as API
    participant D as PostgreSQL
    A->>S: finished trace enters a bounded queue
    Note over A: continues at once
    S->>P: POST /traces/batch
    P->>D: one transaction, ON CONFLICT DO NOTHING
    P-->>S: accepted, duplicate and rejected traces
    Note over S,P: network errors and 429/5xx are retried with backoff
```

1. A context variable holds the active span, so nesting works across `await` without passing
   anything around.
2. When the root span ends, the trace enters a bounded queue. A full queue drops the trace and
   counts it. The application never waits.
3. The API validates each trace on its own, so one bad trace does not reject a batch. It stores the
   others with their spans in one transaction. `UNIQUE (project_id, external_id)` makes a resend
   harmless.

Delivery is at least once and storage is once per trace id. A trace is lost if the process is
killed, the queue overflows, or an outage outlasts the retries.

## How an evaluation job runs

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> RUNNING: worker takes the lock
    RUNNING --> COMPLETED
    RUNNING --> PARTIALLY_COMPLETED: some cases failed for good
    RUNNING --> FAILED: nothing usable, or too many attempts
    QUEUED --> CANCELLED
    RUNNING --> CANCELLED
```

1. The API commits a `QUEUED` job and answers. Then it sends the job's id to Redis. A failed send
   is not an error.
2. A PostgreSQL advisory lock makes sure that a message delivered twice runs once.
3. Cases run concurrently, within the limit of each provider. Each output is committed before it
   is evaluated. Results and counters commit together, and a unique key rejects duplicates.
4. Temporary provider errors leave a case unfinished, and the next attempt runs only those.
   After the last attempt the job ends as `PARTIALLY_COMPLETED` or `FAILED`.
5. Every 30 seconds a sweep resends jobs that never reached a worker, and jobs whose worker has
   been silent for 10 minutes.

The dashboard polls the job for progress.

## The dashboard

The browser talks only to the Next.js server. That server keeps the access and refresh tokens in
`httpOnly` cookies and adds them to API calls, so scripts in a page cannot read them. The filters
of a page live in its URL, so a view can be shared. TypeScript types come from the OpenAPI
schema, and CI fails when they are out of date.

## Tenant isolation

- One function, `require_project`, leads to all project data. Denied access gives the same 404 as a
  missing row, so ids cannot be probed.
- Child tables reference `(project_id, id)`, so PostgreSQL itself rejects a link between projects.
  A test reads the live schema and fails if a new table leaves this out.

## Unknown is not zero

Token counts and costs can be null from the SDK to the dashboard. The total of a trace is unknown
when any of its model calls did not report usage. Cost is always an estimate from prices that the
workspace entered. No prices ship with the project, and provider invoices are not read.

## Failure behaviour

| Failure | What happens |
|---|---|
| Redis is down | Runs are accepted and start when it returns. Rate limits use local memory |
| Worker is killed | Finished cases are kept, and the sweep gives the job to another worker |
| Provider is down | Retries with backoff, then the case is marked as failed with the reason |
| PostgreSQL is down | `/health/ready` fails and requests get an error. The SDK retries, then drops |
| TraceProof is down | The traced application is not affected |
