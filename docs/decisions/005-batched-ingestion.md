# 005: Batched ingestion, dropped when full

**Context.** Sending each trace at once is simple and shows it immediately. Batches use far fewer
requests.

**Decision.** The SDK sends batches of up to 50 traces or once per second. The queue is bounded, and new
traces are dropped and counted when it is full.

**Why.** Observability must not slow down or break what it observes. Measured with 8 clients: 199 traces/s
one by one, 874 in batches.

**Consequences.** Traces appear about a second late, and those in memory are lost when a process is
killed. Whoever needs every trace, for an audit for example, needs a durable queue instead.
