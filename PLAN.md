# Implementation plan

Each phase ends with its tests passing and `PROGRESS.md` updated. `PROGRESS.md` is the only
place that says what is finished; this file describes intent.

| Phase | Scope | Done when |
|---|---|---|
| 1. Foundation | Workspace, domain types, database models, migrations, Docker services | Migrations upgrade and downgrade on real PostgreSQL |
| 2. Tracing and SDK | SDK, authentication, projects, API keys, trace ingestion and queries | An instrumented app's nested spans are stored once, even when resent |
| 3. Evaluation engine | Deterministic, semantic, judge, RAG and agent evaluators; provider adapters; datasets | Each metric is tested against hand-computed values |
| 4. Experiments | Prompt versions, workers, comparison, quality gates, CLI | A planted prompt regression makes `traceproof ci` exit with 1 |
| 5. Frontend | Next.js dashboard over the real API | Browser tests pass against a running backend |
| 6. Demo applications | Support assistant, complaint RAG, tool-calling agent, 100+ benchmark cases | All three run offline and appear in the dashboard |
| 7. Production readiness | Load tests, security review, CI/CD, documentation | Benchmarks are measured and recorded with their environment |

## Component boundaries

```text
core  <-  providers  <-  evaluators
core  <-  database
evaluators, database, observability  <-  worker  <-  api
sdk   (standalone; talks to the api over HTTP only)
web   (talks to the api over HTTP only)
```

## Constraints

- No paid API calls. Hosted adapters are tested against recorded or stubbed HTTP responses.
- No external deployment or publishing without the owner's approval.
- Synthetic results are always labelled as synthetic.
