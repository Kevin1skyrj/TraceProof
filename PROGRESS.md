# Progress

Only finished and tested work is marked done.

| Phase | Status |
|---|---|
| 1. Foundation | Mostly done. Docker services, seed data and the ER diagram are missing |
| 2. Tracing and SDK | Done for the core path. Runnable SDK examples are part of phase 6 |
| 3. Evaluation engine | Mostly done. Judge consistency has not been measured on a labelled set |
| 4. Experiments | In progress. See "Next" |
| 5. Frontend | Not started |
| 6. Demo applications | Not started |
| 7. Production readiness | Not started |

## Done

- Original tool moved to `legacy/` unmodified; its 19 tests pass there.
- Database: 26 tables, one migration, checked on PostgreSQL 16.2 for upgrade, downgrade and
  drift.
- SDK: nested spans, async and thread propagation, sampling, redaction, batching, retries,
  bounded queue, graceful shutdown.
- API: accounts, workspaces, projects, API keys, traces, datasets with JSONL import, versioned
  prompts, experiments, evaluation jobs, run comparison and regression reports.
- Providers: Anthropic, OpenAI-compatible, Gemini, Ollama and offline adapters.
- Evaluators: 37, covering deterministic, semantic, judge, RAG and agent metrics.
- CLI: `evaluate`, `compare`, `ci`, `report` and `datasets check`. `examples/prompt-regression`
  has a planted regression that makes `traceproof ci` exit with 1.
- Worker: retries only what failed, resumes after a crash, cancels, reports progress and gives
  up on jobs that keep killing their worker.

Last full run, 2026-12-31: 221 unit, 65 integration and 19 legacy tests passed; mypy (strict)
and Ruff were clean.

## Known problems

- An `idempotency_key` longer than 163 characters overflows its database column, because the
  experiment id is put in front of it. The API accepts up to 200.
- `evaluation_jobs.experiment_run_id` has no index, so looking up a run's job scans the table.

## Next

1. Fix the two problems above.
2. Remaining phase 4 API: analytics, sessions, feedback, members, provider limits, prices.
3. CLI `datasets import` and `experiments run`.
4. A test of the worker through Celery and a broker, and CI for the new test suites.
5. Phase 5, the dashboard.

## Not verified

- **Docker.** No Compose file exists yet. PostgreSQL tests run on an embedded server.
- **Redis and Celery.** Job execution is tested by calling it directly. Provider limits are
  tested on a simulated Redis. No job has gone through a real broker.
- **Hosted models.** No provider API has been called; adapters are tested on stubbed HTTP.
- **CI.** The GitHub workflow runs only the legacy tests.
- **Coverage and speed.** Neither has been measured.
