# Contributing

## Set up

You need [uv](https://docs.astral.sh/uv/) and Node.js 22. Docker is optional.

```bash
uv sync
npm --prefix apps/web ci
uv run pre-commit install
```

The `Makefile` lists the common commands. Each of them also works when typed by hand.

## Before you open a pull request

```bash
uv run ruff check . && uv run ruff format .
make types
uv run pytest
cd apps/web && npm run lint && npm run typecheck && npm test
```

Tests use an embedded PostgreSQL, or the server in `TEST_DATABASE_URL`. They create databases of
their own and do not touch existing ones.

## Rules that are easy to miss

- **API change:** run `npm run types` in `apps/web`, then `uv run python scripts/export_docs.py`.
- **Model change:** add an Alembic migration. A test compares models and migrations. A table that
  belongs to a project needs a foreign key on `(project_id, ...)`.
- **Evaluator change:** raise `version` when the same input could get another score. The same goes for
  the text of a judge rubric.
- **New evaluator:** put a worked example with a value computed by hand in the test.
- **Benchmark cases:** edit `scripts/build_benchmark.py`, not the JSONL file.
- **Unknown values** stay `None`. Never replace them with 0.
- **Prices and measurements:** no price without a source, and no number that was not measured. Results
  of the offline stand-ins are always labelled as synthetic.
- **Data:** only invented people, complaints and transactions. Never commit a key.

Record a decision that others will question in `docs/decisions/`.
