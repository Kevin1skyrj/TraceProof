# Database design

PostgreSQL 16 or later, 26 tables, SQLAlchemy 2 models and Alembic migrations. The
[schema reference](reference/schema.md) lists every column and is generated from the models.

## Main entities

```mermaid
erDiagram
    workspaces ||--o{ workspace_memberships : has
    users ||--o{ workspace_memberships : has
    workspaces ||--o{ projects : owns
    projects ||--o{ api_keys : has
    projects ||--o{ traces : receives
    traces ||--o{ spans : contains
    traces ||--o{ human_feedback : gets
    projects ||--o{ datasets : has
    datasets ||--o{ dataset_versions : has
    dataset_versions ||--o{ dataset_examples : contains
    projects ||--o{ prompt_templates : has
    prompt_templates ||--o{ prompt_versions : has
    dataset_versions ||--o{ experiments : used_by
    prompt_versions |o--o{ experiments : used_by
    experiments ||--o{ experiment_runs : has
    experiment_runs ||--|| evaluation_jobs : executed_by
    experiment_runs ||--o{ run_outputs : produces
    experiment_runs ||--o{ evaluation_results : produces
    dataset_examples ||--o{ evaluation_results : scored_in
    experiment_runs ||--o{ regression_reports : compared_in
```

The [full diagram](reference/schema.md) has all tables.

## Rules the database enforces

| Rule | How |
|---|---|
| No link between projects | Every child references `(project_id, id)` of its parent |
| A resent trace is stored once | Unique `(project_id, external_id)` |
| A repeated task cannot duplicate a result | Unique key on run, example and evaluator |
| A run has one job | Unique `experiment_run_id` on the job |
| An unavailable result has no score | Check constraint |
| A trace cannot end before it starts | Check constraint |
| A dataset version used by an experiment stays | Foreign key without cascade |

Versions of prompts and datasets, and the configuration of an experiment, are never updated. A
change creates a new version. A content hash makes an identical import return the existing one.

## JSONB or columns

Whatever is filtered, sorted or summed is a column: status, times, tokens, cost, model, outcome.
Whatever has a shape of its own is JSONB: inputs, outputs, attributes, evidence, and the
configuration of evaluators. Costs are `NUMERIC`, never floating point. All times are UTC with
time zone.

## Indexes

They follow the queries of the dashboard: traces by project and time, with or without status;
tags through a GIN index; spans by project, kind and time; results by project, evaluator and
time. Lists of traces use keyset pagination, so page 100 costs as much as page 1.

## Retention

Each workspace sets how many days traces are kept. Before the worker deletes expired traces, it adds
their usage to hourly totals in `usage_metrics`. Cost history therefore survives, while content does
not. Evaluation results stay and lose only their link to the trace.

## Migrations

```bash
DATABASE_URL=postgresql://... uv run python -m traceproof_database.migrate upgrade
```

Tests run the migrations up, down to nothing and up again, and compare the result with the models.
