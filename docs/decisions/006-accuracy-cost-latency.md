# 006: Accuracy, cost and latency are separate gates

**Context.** One combined score is easy to rank and hides what was traded for what.

**Decision.** No combined score. Quality, mean cost and P95 latency each have a threshold, and the
comparison page plots quality against cost and latency.

**Consequences.** A person or a team has to say which trade is acceptable, in a file under version
control. An unknown cost fails a cost gate instead of counting as free.
