# Architecture

TraceProof is a monorepo with a FastAPI backend, a Celery worker, a Next.js dashboard, a Python SDK
and a CLI. PostgreSQL is the only store of record. Redis carries job ids and rate-limit counters.

- [docs/architecture.md](docs/architecture.md): components, data flow, job states and failures
- [docs/database-design.md](docs/database-design.md): tables, constraints and indexes
- [DECISIONS.md](DECISIONS.md): why it is built this way
