# 002: PostgreSQL for traces too

**Context.** Traces are written once and read in aggregates, which is what columnar databases such as
ClickHouse are made for. Everything else here is relational.

**Decision.** One PostgreSQL for all of it.

**Why.** Traces link to results, feedback and datasets, and tenant isolation rests on foreign keys. A
second database would need its own isolation, migrations, backups and a way to stay in step. With
22,280 spans, the P95 aggregate over a week takes 1.2 ms.

**Consequences.** Aggregates get slower as a project grows, because they read rows. The measured data
set is small and says nothing about millions of spans.

**Revisit when** dashboard queries exceed about a second. First partition by month and compute hourly
totals ahead of time, as already done for expired traces. Then move only spans to a columnar store.
