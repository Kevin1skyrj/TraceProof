# Engineering decisions

Short index of decisions. Longer records go in `docs/decisions/`.

## D-001: The original tool moved to `legacy/`, unmodified

**Context.** The SDK must support `from traceproof import TraceProof`. A root-level
`traceproof.py` shadows any installed `traceproof` package whenever Python starts in the
repository root.

**Decision.** Move the tool, its tests, demo and fixtures to `legacy/` without editing them.
File hashes were checked before and after the move. Its CI job runs from that directory.

**Consequence.** `python traceproof.py` now has to be run from `legacy/`.

## D-002: Python 3.12 with a uv workspace

One lockfile covers separately installable packages. The SDK depends only on HTTPX, so
instrumenting an application does not pull in the server's dependencies. Development is
pinned to 3.12 because `pgserver` publishes no wheels for later versions.

## D-003: Missing ground truth is `UNAVAILABLE`, not a failure

`Outcome` has four values: `PASSED`, `FAILED`, `UNAVAILABLE` and `ERROR`. Pass rates divide by
measured results only. In `Expectation`, `None` means unlabelled and `[]` means that none are
expected, because the two lead to different metrics.

**Trade-off.** A pass rate alone can hide low coverage, so reports must show the unavailable
and error counts beside it.

## D-004: Integration tests use real PostgreSQL, not SQLite

The schema relies on JSONB, `ON CONFLICT` and PostgreSQL locking. SQLite would test different
behaviour. Tests use `TEST_DATABASE_URL` when it is set and an embedded server otherwise.

## D-005: Provider adapters use HTTPX, not vendor SDKs

Four providers share one implementation of timeouts, retries and error types, and tests can
stub HTTP in one place. **Trade-off.** API changes have to be followed by hand.

## D-006: Quality gates fail closed

A gate whose metric is missing or unknown fails. A misspelled name or an evaluator that never
ran would otherwise let a regression through.

## D-007: The jobs table is the source of truth, not the broker

Redis carries only job ids. Losing a message delays a job and duplicating one does nothing.
