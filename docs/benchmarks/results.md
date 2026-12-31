# Benchmark results

Measured on 2026-12-31, with the code as published ([raw data](2026-12-31.json)):

```bash
BENCH_DATABASE_URL=postgresql://... uv run python scripts/benchmark.py --out results.json
```

**How far to trust the figures.** Three runs a few hours earlier agreed with each other and were 20 to
45% slower almost everywhere ([raw data](2026-12-31-earlier.json)), also in code that had not changed.
A laptop's clock speed depends on heat and power. So read these as orders of magnitude and compare only
within one run. The ratios below were similar in both sessions.

## Environment

| | |
|---|---|
| Machine | AMD Ryzen 7 7840HS, 8 cores and 16 threads, 15.3 GB memory, Windows 11 |
| Software | Python 3.12.16, PostgreSQL 16.2 (embedded), one uvicorn process |
| Load | 8 clients on the same machine, which compete with the server for the CPU |
| Data | 6,651 traces with 22,280 spans, all generated |

These numbers compare choices within TraceProof. They do not predict the speed of a production
server, and the data set is small.

## SDK

| Case | Per trace |
|---|---|
| Trace with 3 spans | 51.6 µs |
| The same, not sampled | 10.3 µs |

This is the time added to the application. Sending happens in a background thread.

## Ingestion: single or batched

| 8 clients | Traces/s | Spans/s | P50 | P95 | P99 |
|---|---|---|---|---|---|
| One trace per request | 199 | 674 | 38.8 ms | 47.4 ms | 107 ms |
| 50 traces per request | 874 | 2,955 | 460 ms | 529 ms | 567 ms |

Batches carry 4.4 times as many traces, because 50 of them share one request and one transaction.
Each batch takes longer, which nobody waits for: the SDK sends in the background.

## API and database

| One client | P50 | P95 | P99 |
|---|---|---|---|
| List 50 traces | 6.2 ms | 7.5 ms | 9.7 ms |
| Search by name | 8.8 ms | 10.3 ms | 12.4 ms |
| One trace with its spans | 2.9 ms | 3.4 ms | 3.5 ms |
| Overview of 7 days | 15.7 ms | 21.1 ms | 23.6 ms |
| Latency page of 7 days | 22.4 ms | 26.9 ms | 27.8 ms |

With 8 clients, listing reaches 229 requests/s at P50 31, P95 41 and P99 106 ms.

| Query alone | P50 | P95 |
|---|---|---|
| Newest 50 traces | 0.71 ms | 0.83 ms |
| Spans of one trace | 0.23 ms | 0.34 ms |
| P95 latency over 7 days | 1.22 ms | 1.61 ms |

The queries take about a tenth of the request time. The rest is authentication, validation,
serialization and the framework, so a faster database would not make these pages faster.

The API process used 127 MB at rest and 147 MB after ingestion.

## Evaluation: sequential or concurrent

| Case | Result |
|---|---|
| 12 rule-based evaluators, in memory | 4,295 cases/s |
| Worker job, 100 recorded outputs, 1 at once | 0.63 s |
| Worker job, 100 recorded outputs, 8 at once | 0.56 s |
| Worker job, 24 model calls, 1 at once | 5.04 s |
| Worker job, 24 model calls, 4 at once | 1.29 s |
| Worker job, 24 model calls, 8 at once | 0.66 s |

The model calls are **simulated** by waiting 200 ms. Concurrency pays when a job waits for a
provider: 7.6 times faster at 8. It hardly helps for rules, which wait only for the database.

## Retrieval: cached or not

Hybrid search over 20 chunks takes 361 µs with cached query vectors and 478 µs without. The offline
embedder is a hash function. With a hosted embedding model, the saving would be a network call.

## Prompts

The support assistant on its 26 cases, with rule-based stand-ins for the model:

| Prompt | Cases passed | Mean refusal score |
|---|---|---|
| v1 | 22 of 26 | 0.846 |
| v2, planted regression | 19 of 26 | 0.769 |

## Offline judge against labels

`uv run python scripts/calibrate_judge.py`, on 24 hand-labelled groundedness cases, each judged
three times:

| Measure | Value |
|---|---|
| Same verdict on each repeat | 1.00 |
| Agreement with the labels | 0.62 |
| Cohen's kappa | 0.25 |

It is perfectly consistent and often wrong, which is why consistency alone says nothing about
quality. It passes wrong numbers, negations and swapped roles, because the words are the same. It
fails correct paraphrases, because the words differ.

## Failure tests

Run once against the Docker stack (PostgreSQL 17, Redis 7, Celery):

| Failure | Outcome |
|---|---|
| Redis stopped, then a run is requested | Accepted after 4.0 s; the next request took 0.01 s. The run finished 31 s after Redis returned |
| Worker killed with 4 jobs running and 32 waiting | After a restart all 40 jobs finished within 33 s, each with exactly 78 results |

In the second test, the clock of the 4 running jobs was moved forward by 11 minutes. Without that,
they wait until the worker has been silent for 10 minutes.

## Not measured

- Cost and speed of evaluation with real model providers. That needs paid calls.
- Several API processes, a separate database server, or millions of traces.
- Alternative providers.
