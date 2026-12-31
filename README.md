# TraceProof

An open-source platform for tracing LLM applications, evaluating their answers and stopping
regressions before release. It runs on your own machine, and the whole demo works offline
without a paid API key.

![Comparison of two prompt versions, with the cases that got worse](docs/images/regression-report.png)

## The problem

A changed prompt, model or retriever can raise the average score and still break answers that
used to be right. Averages hide this, and reading outputs by hand does not scale. TraceProof
keeps what an application did, scores it case by case, and compares each case with a baseline.

In the demo, a "shorter" support prompt loses one line. Every aggregate still looks plausible,
but the assistant now answers questions it should decline. The comparison names those cases, and
`traceproof ci` exits with code 1.

## What it does

- **Tracing.** A Python SDK records nested spans for prompts, model calls, retrieval and tools,
  in the background and with secrets redacted by key name.
- **Evaluation.** 37 evaluators: rules, embeddings, LLM judges, retrieval and agent metrics.
  Missing ground truth is reported as unavailable and never counted as zero.
- **Experiments.** Immutable prompt and dataset versions, and configurations that cannot change
  after a run. Two runs are compared only when dataset and evaluators match.
- **Quality gates.** Thresholds in YAML, and HTML, Markdown, JSON and JUnit reports.
- **Dashboard.** Traces, cost, latency, failures, comparisons, human feedback and settings.
- **Teams.** Workspaces with four roles, project API keys, an audit log and trace retention.

| Trace | Overview |
|---|---|
| ![Timeline of one trace](docs/images/trace.png) | ![Overview of a project](docs/images/overview.png) |

The screenshots show the demo data. It is synthetic: rule-based stand-ins answered, not real
models.

## Architecture

```mermaid
flowchart LR
    app[Your application<br/>+ Python SDK] -->|batches of traces| api
    cli[CLI / CI job] --> api
    browser[Browser] --> web[Dashboard<br/>Next.js]
    web -->|adds the token on the server| api[API<br/>FastAPI]
    api --> pg[(PostgreSQL)]
    api -->|job ids only| redis[(Redis)]
    redis --> worker[Worker<br/>Celery]
    worker --> pg
    worker --> models[Model providers<br/>or offline stand-ins]
```

PostgreSQL holds everything that matters. Redis can be lost without losing a job.
[Architecture](docs/architecture.md) explains the paths through the system.

## Quick start

With Docker:

```bash
python scripts/make_env.py                       # writes .env with random secrets
docker compose up --build --detach --wait
docker compose --profile demo run --rm demo      # demo data; prints the sign-in details
```

Open <http://localhost:3000>. The API documentation is at <http://localhost:8000/docs>.

Without Docker, with [uv](https://docs.astral.sh/uv/) and Node.js 22:

```bash
uv sync
uv run python scripts/dev_stack.py               # API, worker and an embedded PostgreSQL
npm --prefix apps/web ci && npm --prefix apps/web run dev            # second terminal
uv run python -m traceproof_examples.seed --url http://localhost:8000   # third terminal
```

## Trace an application

```python
from traceproof import TraceProof

client = TraceProof(api_key="tp_...", project="support")


@client.trace("answer")
def answer(question: str) -> str:
    with client.span("search", kind="retrieval") as span:
        documents = search(question)
        span.set_output(documents)
    with client.span("generate", kind="llm") as span:
        reply = call_model(question, documents)
        span.set_model("your-model", provider="openai").set_output(reply.text)
        span.set_usage(input_tokens=reply.input_tokens, output_tokens=reply.output_tokens)
    return reply.text
```

Async functions, threads, sampling and redaction are covered in the [SDK guide](docs/sdk-guide.md).

## Evaluate a change

No server is needed. This compares a prompt with a planted mistake to a good one:

```bash
F=examples/prompt-regression
uv run traceproof evaluate --gate --config $F/traceproof.yaml --target $F/app.py:good --out baseline.json
uv run traceproof ci --config $F/traceproof.yaml --target $F/app.py:bad --baseline baseline.json --out report
```

The second command exits with 1 and prints, among others:

```text
  regression mortgage: citation_ids, refusal
  FAIL  refusal: The mean refusal score is 0.666667; at least 1 required
  FAIL  max_regressions: The number of regressions is 3; at most 0 required
```

Exit code 0 means that the gates pass, 1 that a gate fails and 2 that the command could not run.
[evaluation.yml](.github/workflows/evaluation.yml) runs the same check on every pull request.

## Measured results

On one laptop (Ryzen 7 7840HS, Windows 11), with the load generator on the same machine:

| | |
|---|---|
| SDK overhead for a trace with 3 spans | 52 µs |
| Ingestion, batches of 50 traces, 8 clients | 874 traces/s |
| List 50 traces, one client | P50 6 ms, P95 8 ms |
| 24 model calls of 200 ms (simulated), 1 or 8 at once | 5.0 s or 0.7 s |

Runs a few hours apart differed by up to 45%, so these are orders of magnitude. The method, all
numbers and their limits are in [benchmark results](docs/benchmarks/results.md).

## Tests

```bash
uv run pytest                                    # embedded PostgreSQL, no Docker needed
cd apps/web && npm test
cd apps/web && npm run build && npm run test:e2e # needs Chrome
```

On 2026-12-31: 275 unit and 96 integration tests with 95% coverage of the backend (lines and
branches), 60 frontend tests, 9 browser tests and the 19 tests of the original tool passed.

## Limitations

- No hosted model has been called. The Anthropic, OpenAI, Gemini and Ollama adapters are tested
  against stubbed HTTP responses only.
- The offline judge compares words. On 24 labelled cases it agrees with the labels 62% of the
  time, so it shows how the pipeline works and is no measure of quality.
- One laptop was measured. There are no figures for several API servers or large databases.
- There is no single sign-on, password reset by email or streaming ingestion.

Possible next steps: OTLP ingestion, a TypeScript SDK, scheduled evaluation of live traces and
partitioned trace tables.

## Documentation

| | |
|---|---|
| [Architecture](docs/architecture.md) | [Database design](docs/database-design.md) |
| [Evaluation methodology](docs/evaluation-methodology.md) | [Evaluator reference](docs/reference/evaluators.md) |
| [SDK guide](docs/sdk-guide.md) | [API guide](docs/api.md) |
| [Security](docs/security.md) | [Deployment](docs/deployment.md) |
| [Observability](docs/observability.md) | [Decisions](DECISIONS.md) |
| [Demo applications](examples/README.md) | [Contributing](CONTRIBUTING.md) |

The project grew out of a small offline replay tool, which still works in [legacy/](legacy/README.md).

## License

[MIT](LICENSE)
