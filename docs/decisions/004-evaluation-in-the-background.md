# 004: Evaluation runs in the background

**Context.** Evaluating during the request gives an answer at once. It also ties up a connection for as
long as the slowest provider needs.

**Decision.** The server always answers with a job, and clients ask for its progress. The CLI is
synchronous, because a CI job has to wait anyway.

**Consequences.** Progress, cancelling and partial results came nearly for free. Tiny runs take longer
than they would in a request. The dashboard polls instead of using server-sent events: that works
through every proxy and holds no connection open, for a delay of a second or two.
