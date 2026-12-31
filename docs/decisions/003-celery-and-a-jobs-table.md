# 003: Celery, with the jobs table in charge

**Context.** Evaluation runs take minutes and must survive a crash. Options were Celery, a queue inside
PostgreSQL, or a workflow engine such as Temporal.

**Decision.** Celery with Redis for delivery. A PostgreSQL table holds the state. Messages carry only
an id.

**Why.** Celery is widely known and handles scheduling and delivery. Its result store and retries are
weak as a source of truth, so they are not used as one. Losing Redis therefore delays jobs and loses
none. Temporal would give stronger guarantees, for one more system to run.

**Consequences.** Recovery is our own code: a lock, a heartbeat and a sweep. A job whose worker was
killed waits up to 10 minutes. It was tested by killing a worker with 4 running jobs: all finished,
without lost or double results.

**Also.** Since the table is in charge, a small worker without Redis exists for development. That worker
polls the table, and shows that a PostgreSQL queue would work as well for small installations.

**Revisit when** jobs need several dependent steps or waits of days.
