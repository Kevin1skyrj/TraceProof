# Interview preparation

Every number here comes from [benchmark results](benchmarks/results.md) or the test suite. If you
rerun them, update this page.

## The project in two minutes

> Teams that build on language models change prompts, models and retrievers all the time, and it is
> hard to know what a change broke. The average score can go up while answers that used to be right
> go wrong. TraceProof is an open-source platform that makes this visible.
>
> An application sends traces through a small Python SDK, which works in the background so that it
> cannot slow the application down. The API stores them in PostgreSQL. You define a dataset, a prompt
> version and a set of evaluators, and a worker runs the experiment. There are 37 evaluators, from
> simple rules to LLM judges. Then two runs are compared case by case, and thresholds in a YAML file
> decide whether CI passes.
>
> My demo has a planted mistake. A support prompt loses the line that tells the model to admit when it
> does not know. The comparison names exactly the questions it now answers but should not, and the
> CI job fails.
>
> The part I would like to talk about is reliability. Redis carries only job ids, and the database is the
> source of truth. I killed a worker with four jobs running and 32 waiting. After a restart all 40
> finished, with no lost and no double results. The other part is honesty about measurements: a
> missing label is never a zero, an unknown cost is never free, and a gate whose metric is missing
> fails.
>
> It runs offline without paid keys. That is also its main limit: I have not measured real models, and I
> have tested it on one machine only.

## Resume bullets

- Built an open-source LLM evaluation and observability platform (FastAPI, PostgreSQL, Celery, Redis,
  Next.js) with a tracing SDK, 37 evaluators and CI quality gates that catch a planted prompt
  regression case by case.
- Designed fault-tolerant evaluation jobs with idempotent writes, advisory locks and heartbeat recovery;
  after killing a worker with 36 unfinished jobs, all completed with no lost or duplicate results.
- Raised trace ingestion from 199 to 874 traces/s through batching and cut a job of 24 simulated model
  calls from 5.0 s to 0.7 s with bounded concurrency, measured on one laptop.
- Enforced tenant isolation in the database with composite foreign keys, and covered the backend with
  371 tests at 95% line and branch coverage, plus browser tests and Docker-based CI.

Say "simulated" and "one laptop" when asked. Do not claim users, production traffic or measured
improvements of a real model, because there are none.

## Twenty questions

**1. Why not use an average score to compare two prompts?**
It hides opposite changes. In the original example data the candidate passes 8 cases instead of 9. That
looks like one lost case, and is three regressions and two fixes. So the comparison works per case, and
`max_regressions` is a gate of its own.

**2. How do you make sure two runs can be compared?**
Experiments are immutable and hash their dataset. A comparison is refused if the dataset content, the
covered cases, or an evaluator's version or configuration differ. Otherwise a changed evaluator would
look like a changed application.

**3. What happens when a case has no ground truth?**
The evaluator returns `UNAVAILABLE`, which is left out of the mean and counted separately. Zero would punish
the application for a missing label. The reports show how many cases each mean rests on.

**4. How do you know that an LLM judge is right?**
Not without labels. A calibration script judges 24 hand-labelled cases three times each and reports
self-consistency, accuracy and Cohen's kappa. The offline judge is 100% consistent and 62% accurate with
kappa 0.25. That shows why consistency proves nothing. I have not calibrated a hosted judge.

**5. Why Cohen's kappa and not only accuracy?**
With balanced labels, guessing reaches 50%. Kappa subtracts the agreement expected by chance, so 0.62
accuracy turns into only 0.25.

**6. How do you defend a judge against prompt injection?**
The material is sent as JSON in the user message, separate from the rubric, and is declared untrusted. The
reply must match a schema, and claim scores are computed from its lists. Quotes are checked against the
source. This lowers the risk and does not remove it, which is one reason why no gate rests on a judge alone.

**7. What happens if a worker dies in the middle of a job?**
Outputs and results are committed per case. The job's heartbeat stops, and after 10 minutes a sweep sends it
again. The next worker takes an advisory lock and runs only what is missing. The lock belongs to a
database session, so it is released when the worker dies.

**8. What if Redis is down?**
The run is accepted, because the job row is committed before Redis is contacted, and the sweep sends it
later. In a test with Docker, the first request took 4 s because of a timeout, the next 10 ms, and the
job finished 31 s after Redis came back.

**9. Why 10 minutes and not one?**
A provider call may be slow, and sending a job again too early wastes work. It would not corrupt anything,
because the lock and unique keys prevent that. It is a trade of recovery time against noise.

**10. Is delivery exactly once?**
No. Delivery is at least once and storage is idempotent, through unique keys on trace id and on run, case
and evaluator. The effect is that each result exists once. A provider call can happen twice if the worker
dies between the reply and the commit, and that costs money.

**11. How does the SDK avoid slowing the application?**
Finished spans go into a bounded queue in memory, and a thread sends batches. A trace with three spans costs
about 50 µs. If the queue is full, the trace is dropped and counted. Losing data is the better failure for an
observability tool.

**12. How do nested spans work with async code?**
A `ContextVar` holds the active span. Each task gets a copy of the context, so parallel tasks do not mix
their spans. Threads do not inherit it, which is why the SDK has `bind`.

**13. How is one tenant kept out of another's data?**
In two layers. One function checks membership for every route and answers 404. Below it, child tables reference
`(project_id, id)`, so the database rejects a link across projects even if the code has a mistake. A
test reads the live schema and fails if a new table lacks this.

**14. Why PostgreSQL and not ClickHouse?**
Traces are linked to results and feedback, and isolation relies on foreign keys. At the measured size, 22,280
spans, a P95 aggregate takes 1.2 ms. For hundreds of millions I would partition by time, compute totals ahead,
and then move only the spans.

**15. Your query takes 0.7 ms and your endpoint 6 ms. Where is the rest?**
In authentication, building objects, validation, JSON and the framework, on one Python process. A faster
database would not help. I would profile serialization first.

**16. How do you limit calls to a provider across workers?**
With a Redis sorted set for each provider. A call adds an entry with an expiry and counts the entries in one
`MULTI/EXEC` transaction. If the limit was reached already, it removes its entry and waits. The expiry
frees the slot of a crashed worker.

**17. Why are tokens in cookies of the Next.js server and not in local storage?**
Scripts on the page can read local storage. `httpOnly` cookies cannot be read, so injected script cannot steal
the session. Cookies are sent automatically, so the server also checks where a request comes from.

**18. How does refresh token rotation find a theft?**
Each refresh token works once. If it is used again, two parties have it, so the whole family is revoked and
both must sign in. The dashboard shares a renewal between parallel requests, or two tabs would look like a
theft.

**19. What does 95% coverage tell you?**
Which code never ran, and not whether the tests are good. Better evidence: metrics are compared with values
computed by hand, tests run against a real PostgreSQL, and one test needs the planted regression to fail
the gate. Failure tests found problems that coverage would not, such as slow requests while Redis was down.

**20. What would you do next, and what would you do differently?**
Next: calibrate a hosted judge with labels from several people, accept OpenTelemetry traces, and test
with a hundred times more data. Differently: write the outage tests earlier. They changed the design more
than the unit tests did.

## Decisions to understand before you present this

You should be able to explain each one without notes, including what speaks against it.

1. The database, not the queue, owns the state of a job ([003](decisions/003-celery-and-a-jobs-table.md)).
2. Results are compared per case, and only when the runs are compatible.
3. Four outcomes instead of two, and unknown is never zero.
4. Gates fail when a metric is missing.
5. Rules before judges, and calibration before trust ([001](decisions/001-deterministic-and-judge.md)).
6. The SDK drops data when it must choose ([005](decisions/005-batched-ingestion.md)).
7. Composite foreign keys for tenant isolation.
8. One PostgreSQL for everything, and when that stops working ([002](decisions/002-postgresql-for-traces.md)).
9. Tokens stay on the server ([008](decisions/008-tokens-stay-on-the-server.md)).
10. What was *not* measured: real models, large data, several machines.

Good files to read first: [execute.py](../apps/worker/src/traceproof_worker/execute.py),
[deps.py](../apps/api/src/traceproof_api/deps.py),
[runs.py](../packages/core/src/traceproof_core/runs.py),
[base.py](../packages/evaluators/src/traceproof_evaluators/base.py) and
[client.py](../packages/sdk/src/traceproof/client.py).
