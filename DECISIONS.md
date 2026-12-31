# Engineering decisions

The decisions with real alternatives have a record of their own:

| | Trade-off |
|---|---|
| [001](docs/decisions/001-deterministic-and-judge.md) | Rules or LLM judges |
| [002](docs/decisions/002-postgresql-for-traces.md) | PostgreSQL or an analytics database |
| [003](docs/decisions/003-celery-and-a-jobs-table.md) | Celery or other queues |
| [004](docs/decisions/004-evaluation-in-the-background.md) | Evaluation in the request or in the background |
| [005](docs/decisions/005-batched-ingestion.md) | Single or batched ingestion |
| [006](docs/decisions/006-accuracy-cost-latency.md) | Accuracy, cost and latency |
| [007](docs/decisions/007-hosted-and-local-models.md) | Hosted or local models |
| [008](docs/decisions/008-tokens-stay-on-the-server.md) | Tokens in the browser or on the server |

## Smaller decisions

| Decision | Reason |
|---|---|
| The original tool moved to `legacy/`, unmodified | A `traceproof.py` in the root would hide the `traceproof` package |
| Python 3.12 and one lockfile with uv | `pgserver`, the embedded PostgreSQL for tests, has no wheels for later versions |
| The SDK depends only on HTTPX | Tracing an application should not install a server |
| Missing ground truth is `UNAVAILABLE` | Counting it as 0 or 1 falsifies the mean |
| Gates fail when their metric is missing | A misspelled name must not let a release through |
| Integration tests use PostgreSQL, not SQLite | JSONB, `ON CONFLICT` and locks behave differently |
| Denied access answers 404 | A 403 would confirm that the id exists |
| Usage is added to hourly totals before traces are deleted | Cost history outlives private content |
| The worker uses threads | Its work is waiting for providers, and metrics stay in one process |
| Jobs are sent to Redis after the response | A slow or missing Redis must not delay the request |
| Rate limits fall back to local memory | An outage of Redis should neither block users nor remove all limits |
| Login limits per address *and* per account | One stops guessing at many accounts, the other at one account |
| Telemetry of TraceProof is off by default | Nothing leaves the machine unasked |
| TypeScript 5, ESLint 9 and TanStack Table 8 are pinned | The plugins in use do not support the next major versions yet |
