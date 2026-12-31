# Implementation plan

All seven phases are done. [PROGRESS.md](PROGRESS.md) has the evidence and what was not verified.

| Phase | Scope | Done when |
|---|---|---|
| 1. Foundation | Workspace, domain types, database, migrations, Docker services | Migrations run up and down on real PostgreSQL |
| 2. Tracing and SDK | SDK, authentication, projects, API keys, ingestion, queries | Nested spans are stored once, even when resent |
| 3. Evaluation engine | Evaluators, provider adapters, datasets, judge calibration | Metrics match values computed by hand |
| 4. Experiments | Prompt versions, workers, comparison, gates, CLI | A planted regression makes `traceproof ci` exit with 1 |
| 5. Frontend | Dashboard over the real API | Browser tests pass against a running backend |
| 6. Demo applications | Three applications, 100 benchmark cases | All run offline and appear in the dashboard |
| 7. Production readiness | Load tests, security review, CI, documentation | Measurements are recorded with their environment |

## Constraints

- No paid API calls. Hosted adapters are tested against stubbed replies.
- No external deployment or publishing without the owner's approval.
- Synthetic results are always labelled as synthetic.

## Ideas for later

- OTLP ingestion and a TypeScript SDK
- Scheduled evaluation of a sample of live traces
- Partitioned trace tables and hourly totals for recent data
- Labels from several reviewers, and agreement between them
- Single sign-on and password reset
