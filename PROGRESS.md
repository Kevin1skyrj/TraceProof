# Progress

All seven phases of [PLAN.md](PLAN.md) are done. This page says how that was checked, and what was not.

## Checked on 2026-12-31

| Check | Result |
|---|---|
| Unit tests | 275 passed |
| Integration tests, with PostgreSQL and a real Celery worker | 96 passed |
| Coverage of the backend, lines and branches | 95% |
| Tests of the original tool in `legacy/` | 19 passed |
| Frontend tests | 60 passed |
| Browser tests against a running stack | 9 passed |
| Ruff, mypy (strict), ESLint, TypeScript, Prettier | clean |
| Benchmark of 100 synthetic cases, offline | 86 pass; all gates pass |
| Planted prompt regression | `traceproof ci` exits with 1 |
| Docker Compose from nothing, with demo data | All services healthy, all runs completed |
| Redis stopped, worker killed | No job or result lost ([details](docs/benchmarks/results.md#failure-tests)) |
| Independent security review | Findings fixed or [listed](docs/security.md#known-limits) |

## Not verified

- **Hosted models.** No provider API was called. The adapters are tested on stubbed replies.
- **GitHub Actions.** The workflows have not run yet. Most of their commands were run by hand on Windows.
- **A public server.** Nothing was deployed outside one machine.
- **Large data and several servers.** The largest test had 22,280 spans and one API process.
- **Judges.** Only the offline stand-in was calibrated, and it agrees with the labels 62% of the time.
